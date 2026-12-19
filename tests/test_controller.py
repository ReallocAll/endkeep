from __future__ import annotations

import os
import subprocess
import threading
import time
from pathlib import Path

import pytest

from endstone_endkeep.repository.controller import RepositoryController
from endstone_endkeep.repository.lock import RepositoryLock, RepositoryLockError
from endstone_endkeep.repository.transaction import RepositoryTransaction
from tests.standalone_fixture import add_raw


def settings(**overrides):
    return (
        dict(
            compression_level=6,
            compression_threads=1,
            max_pending=18,
            max_age_days=3,
            min_free_space_gib=0,
            keep_days=7,
            keep_last=28,
            verify_mode="normal",
        )
        | overrides
    )


@pytest.fixture
def binary():
    value = os.environ.get("ENDKEEP_NATIVE_REPLAY")
    if not value:
        pytest.skip("native engine executable is not configured")
    return Path(value).resolve(strict=True)


def controller(storage, binary, **overrides):
    return RepositoryController(storage, priority="background", native_binary=binary, **settings(**overrides))


def result(service):
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        value = service.poll_result()
        if value is not None:
            return value
        time.sleep(0.01)
    pytest.fail("repository task did not finish")


def wait_closed(service):
    deadline = time.monotonic() + 10
    while service._owns and time.monotonic() < deadline:
        time.sleep(0.01)
    assert not service._owns


def test_controller_poll_and_status_do_not_access_disk(binary, tmp_path, monkeypatch):
    service = controller(tmp_path, binary)
    try:
        assert result(service)["kind"] == "startup"

        def forbidden(*args, **kwargs):
            pytest.fail("main-thread poll touched repository disk")

        monkeypatch.setattr(service.manifests, "load_current", forbidden)
        monkeypatch.setattr(service.queue, "pending", forbidden)
        assert not service.busy
        assert service.poll_result() is None
        assert service.status["repository"]["snapshots"] == 0
        assert service.list_snapshots()["snapshots"] == []
    finally:
        service.close()
        wait_closed(service)


def test_controller_reload_does_not_wait_or_admit_second_writer(binary, tmp_path, monkeypatch):
    storage = tmp_path / "backups"
    service = controller(storage, binary)
    other = None
    entered, release = threading.Event(), threading.Event()
    try:
        assert result(service)["kind"] == "startup"
        first, second = "20261014-120000", "20261014-130000"
        add_raw(storage, first, [(b"a", b"first")], b"first")
        add_raw(storage, second, [(b"a", b"second")], b"second")
        original = RepositoryTransaction.commit

        def blocked(transaction, manifest):
            def hook(point):
                if point == "after_manifest_fsync":
                    entered.set()
                    assert release.wait(10)

            transaction.fault_hook = hook
            return original(transaction, manifest)

        monkeypatch.setattr(RepositoryTransaction, "commit", blocked)
        assert service.start_maintenance("LOGIC_ONLY")
        assert entered.wait(5)
        started = time.monotonic()
        service.close()
        assert time.monotonic() - started < 0.5
        with pytest.raises(RepositoryLockError):
            with RepositoryLock(storage / "worker-owner"):
                pass
        other = controller(storage, binary)
        assert not other.ready
        assert not other.start_maintenance("LOGIC_ONLY")
        release.set()
        assert result(other)["kind"] == "startup"
        assert [n.snapshot for n in other.manifests.load_current().chain] == [first]
        assert (storage / "raw" / second).is_dir()
        assert other.start_maintenance("LOGIC_ONLY")
        assert not result(other)["maintenance"]["failures"]
        assert [n.snapshot for n in other.manifests.load_current().chain] == [first, second]
    finally:
        release.set()
        service.close()
        wait_closed(service)
        if other is not None:
            other.close()
            wait_closed(other)


def test_full_controller_honors_deep_verify(binary, tmp_path):
    service = controller(tmp_path, binary, verify_mode="deep")
    try:
        assert result(service)["kind"] == "startup"
        assert service.start_maintenance("FULL", request_id="scheduled")
        payload = result(service)
        assert payload["kind"] == "maintenance"
        assert payload["request_id"] == "scheduled"
        assert payload["maintenance"]["verify"]["deep"]
    finally:
        service.close()
        wait_closed(service)


@pytest.mark.skipif(os.name != "posix", reason="FIFO blocking I/O fixture")
def test_native_parent_pipe_eof_terminates_blocked_child(binary, tmp_path):
    fifo = tmp_path / "blocked-object"
    os.mkfifo(fifo)
    p = subprocess.Popen(
        [str(binary), "--parent-watch", "--inspect-object", str(fifo)],
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        time.sleep(0.1)
        assert p.poll() is None
        p.stdin.close()
        assert p.wait(timeout=3) != 0
    finally:
        if p.poll() is None:
            p.kill()
            p.wait()


def test_invalid_catalog_does_not_report_successful_startup(binary, tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "catalog.json").write_text("{", encoding="utf-8")
    service = controller(tmp_path, binary)
    try:
        failure = result(service)
        assert failure["kind"] == "error" and failure["job"] == "startup"
        assert not service.ready
        assert not service.start_maintenance("FULL")
    finally:
        service.close()
        wait_closed(service)


def test_failed_compression_defers_cleanup(binary, tmp_path, monkeypatch):
    service = controller(tmp_path, binary, keep_days=0, keep_last=1)
    try:
        assert result(service)["kind"] == "startup"
        for i in range(2):
            add_raw(tmp_path, f"20261219-00000{i}", [(b"a", bytes([i]))], b"level")
        assert service.start_maintenance("LOGIC_ONLY")
        assert len(result(service)["maintenance"]["committed"]) == 2
        head = service.manifests.load_current()
        add_raw(tmp_path, "20261219-000002", [(b"a", b"2")], b"level")

        def fail(*args, **kwargs):
            raise OSError("simulated read failure")

        monkeypatch.setattr(service.logicalizer, "logicalize", fail)
        assert service.start_maintenance("FULL")
        report = result(service)["maintenance"]
        assert report["failures"] and report["retention"] is None and report["gc"] is None
        assert service.manifests.load_current() == head
        assert len(service.rows) == 3
    finally:
        service.close()
        wait_closed(service)
