from __future__ import annotations

import os
from pathlib import Path

import pytest

from endstone_endkeep.repository.logicalize import Logicalizer
from endstone_endkeep.repository.progress import JobCancelled
from tests.test_logicalize_integration import _raw_snapshot


@pytest.fixture
def binary() -> Path:
    value = os.environ.get("ENDKEEP_NATIVE_REPLAY")
    if not value:
        pytest.skip("set ENDKEEP_NATIVE_REPLAY to native engine executable")
    return Path(value)


def test_native_logicalize_matches_python(binary: Path, tmp_path: Path) -> None:
    python = Logicalizer(tmp_path / "python", compression_level=6, compression_threads=1)
    native = Logicalizer(
        tmp_path / "native",
        compression_level=6,
        compression_threads=1,
        native_binary=binary,
        native_fanin=2,
        native_cache=False,
    )
    states = [
        [(b"", b""), (b"a", b"1"), (b"\xff", b"large" * 50000)],
        [(b"a", b"2"), (b"b", b"3")],
        [(b"a", b"2"), (b"b", b""), (b"\xff", b"4")],
        [(b"a", b"2"), (b"\xff", b"4")],
        [(b"a", b"5"), (b"c", b"6")],
        [],
    ]
    for i, state in enumerate(states):
        snapshot = f"20261006-12{i:02d}00"
        a = python.logicalize(_raw_snapshot(python.storage_root, snapshot, state))
        b = native.logicalize(_raw_snapshot(native.storage_root, snapshot, state))
        for field in ("records", "value_bytes", "unchanged", "changed", "inserted", "deleted", "logical_bytes"):
            assert getattr(a, field) == getattr(b, field)
        pm, nm = python.manifests.load_current(), native.manifests.load_current()
        assert pm is not None and nm is not None
        assert pm.chain[-1].object.logical_sha256 == nm.chain[-1].object.logical_sha256
        assert pm.chain[-1].state_sha256 == nm.chain[-1].state_sha256
        assert list(native.reader.iter_state(nm)) == state
        assert not (native.storage_root / "raw" / snapshot).exists()


def test_native_cancel_preserves_raw(binary: Path, tmp_path: Path) -> None:
    native = Logicalizer(tmp_path, compression_level=6, compression_threads=0, native_binary=binary)
    raw = _raw_snapshot(tmp_path, "20261006-120000", [(b"a", b"1")])
    started = False

    def progress(stage, *_args):
        nonlocal started
        if stage == "scan+compress":
            started = True

    def cancel():
        if started:
            raise JobCancelled("cancelled native task")

    with pytest.raises(JobCancelled):
        native.logicalize(raw, progress=progress, cancel_check=cancel)
    assert raw.exists()
    assert native.manifests.load_current() is None
    assert not list(native.objects.incoming_root.glob("*.part"))


def test_latest_cache_and_corruption_fallback(binary: Path, tmp_path: Path, monkeypatch) -> None:
    native = Logicalizer(tmp_path, compression_level=6, compression_threads=0, native_binary=binary)
    assert native.native is not None and native.native.cache is not None
    cache = native.native.cache
    calls = []
    original = native.native.run

    def run(args, cancel_check):
        if args[0] != "--inspect-object":
            calls.append(args[0])
        return original(args, cancel_check)

    monkeypatch.setattr(native.native, "run", run)
    native.logicalize(_raw_snapshot(tmp_path, "20261006-120000", [(b"a", b"1")]))
    assert cache.database.is_dir()
    assert not list(native.work_root.iterdir())
    native.logicalize(_raw_snapshot(tmp_path, "20261006-120100", [(b"a", b"2")]))
    assert calls[-1] == "--logicalize-linked-cache"
    # A valid database with wrong content and a still-valid marker must not be trusted.
    import shutil

    from endstone_endkeep.logical.amulet_reader import write_fresh_leveldb

    shutil.rmtree(cache.database)
    write_fresh_leveldb(cache.database, [(b"a", b"wrong")])
    native.logicalize(_raw_snapshot(tmp_path, "20261006-120200", [(b"a", b"3"), (b"b", b"4")]))
    assert calls[-2:] == ["--logicalize-linked-cache", "--logicalize-linked"]
    manifest = native.manifests.load_current()
    assert manifest is not None
    assert list(native.reader.iter_state(manifest)) == [(b"a", b"3"), (b"b", b"4")]
    assert cache.find(manifest.chain[-1]) == cache.database


def test_cache_not_promoted_on_commit_failure(binary: Path, tmp_path: Path, monkeypatch) -> None:
    from endstone_endkeep.repository.transaction import RepositoryTransaction

    native = Logicalizer(tmp_path, compression_level=6, compression_threads=0, native_binary=binary)
    native.logicalize(_raw_snapshot(tmp_path, "20261006-120000", [(b"a", b"1")]))
    assert native.native is not None and native.native.cache is not None
    marker = native.native.cache.marker.read_bytes()
    index = native.native.cache.root / "ranges.idx"
    original = index.read_bytes()

    def fail(*_args):
        raise OSError("commit failure")

    monkeypatch.setattr(RepositoryTransaction, "commit", fail)
    raw = _raw_snapshot(tmp_path, "20261006-120100", [(b"a", b"2")])
    with pytest.raises(OSError, match="commit failure"):
        native.logicalize(raw)
    assert raw.exists()
    assert native.native.cache.marker.read_bytes() == marker
    assert index.read_bytes() == original


def test_budget_uses_frame_windows(tmp_path: Path) -> None:
    import zstandard

    from endstone_endkeep.repository.native_budget import choose_fanin

    paths = []
    for i in range(30):
        path = tmp_path / f"frame-{i}"
        path.write_bytes(zstandard.ZstdCompressor().compress(b"a" * (2 * 1024**2)))
        paths.append(path)
    assert choose_fanin(paths, 1024**3) == 30
    assert 2 <= choose_fanin(paths, 64 * 1024**2) < 30


@pytest.mark.parametrize("profile", [None, "fast", "balanced", "compact"])
def test_native_restored_database_is_readable_by_amulet(binary: Path, tmp_path: Path, profile: str | None) -> None:
    from endstone_endkeep.logical.amulet_reader import iter_visible_state

    native = Logicalizer(tmp_path, compression_level=6, compression_threads=0, native_binary=binary, native_cache=False)
    native.logicalize(_raw_snapshot(tmp_path, "20261006-120000", [(b"", b"1"), (b"a", b"2")]))
    # More than one write buffer: exercise actual compressed SST blocks, not just WAL replay.
    target = [(b"a", b"changed")] + [(f"b{i:04d}".encode(), b"large" * 24000) for i in range(160)]
    native.logicalize(_raw_snapshot(tmp_path, "20261006-120100", target))
    manifest = native.manifests.load_current()
    assert manifest is not None and native.native is not None
    restored = tmp_path / "restored" / "db"
    native.native.restore_database(restored, manifest, profile=profile)
    assert list(restored.glob("*.ldb")) or list(restored.glob("*.sst"))
    with iter_visible_state(restored) as state:
        assert list(state) == target
    with pytest.raises(FileExistsError):
        native.native.restore_database(restored, manifest, profile=profile)
    invalid = tmp_path / "invalid"
    with pytest.raises(ValueError, match="unknown restore profile"):
        native.native.restore_database(invalid, manifest, profile="invalid")
    assert not invalid.exists()


@pytest.mark.parametrize("profile", [None, "fast", "balanced", "compact"])
def test_native_full_offline_restore(binary: Path, tmp_path: Path, profile: str | None) -> None:
    from endstone_endkeep.logical.amulet_reader import iter_visible_state
    from endstone_endkeep.offline.cli import command_restore

    native = Logicalizer(tmp_path, compression_level=6, compression_threads=0, native_binary=binary)
    first = "20261006-120000"
    state = [(b"a", b"1"), (b"b", b"2")]
    native.logicalize(_raw_snapshot(tmp_path, first, state))
    native.logicalize(_raw_snapshot(tmp_path, "20261006-120100", [(b"c", b"3")]))
    destination = tmp_path / "restored"
    assert command_restore(native.repo_root, destination, first, native_binary=binary, profile=profile) == 0
    with iter_visible_state(destination / "db") as records:
        assert list(records) == state
    assert (destination / "level.dat").read_bytes() == f"sidecar-{first}".encode()


def test_budget_includes_reclaimable_cgroup_file_cache(monkeypatch) -> None:
    from endstone_endkeep.repository import native_budget

    # Simulate a nearly full cgroup after copying a RAW: most charged
    # bytes are inactive file pages, not worker allocations.
    files = {
        "/proc/meminfo": "MemAvailable: 1048576 kB",
        "/proc/self/cgroup": "0::/test",
        "/sys/fs/cgroup/test/memory.max": str(128 * 1024**2),
        "/sys/fs/cgroup/test/memory.current": str(127 * 1024**2),
        "/sys/fs/cgroup/test/memory.stat": f"inactive_file {96 * 1024**2}",
    }
    # Simulate POSIX filesystem semantics even when the test host is Windows.
    from pathlib import PurePosixPath

    class ProcPath(PurePosixPath):
        def read_text(self, *args, **kwargs):
            try:
                return files[str(self)]
            except KeyError:
                raise FileNotFoundError(str(self)) from None

        def exists(self):
            return str(self) in files

    monkeypatch.setattr(native_budget.sys, "platform", "linux")
    monkeypatch.setattr(native_budget, "Path", ProcPath)
    assert native_budget.available_memory() == 97 * 1024**2


def test_adaptive_compression_budget() -> None:
    from endstone_endkeep.repository.native_budget import choose_compression_threads

    mib = 1024**2
    assert choose_compression_threads(6, 4, 1024 * mib) == 4
    assert 0 < choose_compression_threads(6, 4, 128 * mib) < 4
    assert choose_compression_threads(6, 4, 64 * mib) == 0
    assert choose_compression_threads(6, 0, 1024 * mib) == 0
    assert choose_compression_threads(19, 4, 128 * mib) == 0


def test_native_controller_cache_lifecycle(binary: Path, tmp_path: Path, monkeypatch) -> None:
    from tests.test_controller import controller, result, wait_closed

    service = controller(tmp_path, binary)
    try:
        assert result(service)["kind"] == "startup"
        assert service.logicalizer.native.cache is not None
        _raw_snapshot(tmp_path, "20261006-120000", [(b"a", b"1")])
        assert service.start_maintenance("LOGIC_ONLY")
        assert not result(service)["maintenance"]["failures"]
        cache = service.logicalizer.native.cache.root
        assert cache.is_dir()
    finally:
        service.close()
        wait_closed(service)
    service = controller(tmp_path, binary, cache_latest_state=False)
    try:
        assert result(service)["kind"] == "startup"
        assert service.logicalizer.native.cache is None
        assert not cache.exists()
    finally:
        service.close()
        wait_closed(service)
    service = controller(tmp_path, binary)
    try:
        assert result(service)["kind"] == "startup"
        _raw_snapshot(tmp_path, "20261006-120100", [(b"a", b"2")])
        assert service.start_maintenance("LOGIC_ONLY")
        assert not result(service)["maintenance"]["failures"]
        assert cache.is_dir()
        monkeypatch.setattr(service.queue, "free_space_allows", lambda *_: False)
        assert service.start_pre_capture(required_bytes=1024**3)
        result(service)
        assert not cache.exists()
    finally:
        service.close()
        wait_closed(service)


def test_native_maintenance_matches_python(binary: Path, tmp_path: Path) -> None:
    from endstone_endkeep.repository.mutation import SnapshotMutator
    from endstone_endkeep.repository.verify import RepositoryVerifier

    states = [
        [(b"a", b"1"), (b"b", b"old")],
        [(b"a", b"2"), (b"c", b"new")],
        [(b"a", b"1"), (b"b", b"old"), (b"d", b"x")],
        [(b"a", b"3"), (b"e", b"")],
        [(b"a", b"3"), (b"f", b"last")],
    ]
    python = Logicalizer(tmp_path / "python", compression_level=6, compression_threads=1)
    native = Logicalizer(
        tmp_path / "native", compression_level=6, compression_threads=1, native_binary=binary, native_fanin=2
    )
    for i, state in enumerate(states):
        snapshot = f"20261006-12{i:02d}00"
        for engine in (python, native):
            engine.logicalize(_raw_snapshot(engine.storage_root, snapshot, state))
    for operation, index in (("delete", 1), ("rollover", 1), ("delete", 0)):
        for engine in (python, native):
            manifest = engine.manifests.load_current()
            assert manifest is not None
            if index >= len(manifest.chain) - 1:
                index = 1
            mutator = SnapshotMutator(engine.manifests, engine.objects, native=engine.native)
            getattr(mutator, operation)(manifest, manifest.chain[index].snapshot)
            RepositoryVerifier(engine.manifests, engine.objects, native=engine.native).verify(deep=True)
        a, b = python.manifests.load_current(), native.manifests.load_current()
        assert a is not None and b is not None
        assert [(n.snapshot, n.state_sha256, n.object.logical_sha256) for n in a.chain] == [
            (n.snapshot, n.state_sha256, n.object.logical_sha256) for n in b.chain
        ]


@pytest.mark.skipif(os.name != "nt", reason="Windows memory query")
def test_windows_memory_budget_is_available() -> None:
    from endstone_endkeep.repository.native_budget import available_memory, choose_compression_threads

    available = available_memory()
    assert available is not None and available > 0
    assert 0 <= choose_compression_threads(6, 4, available) <= 4


def test_compression_budget_respects_ceiling() -> None:
    from endstone_endkeep.repository.native_budget import choose_compression_threads

    assert choose_compression_threads(6, 0, 1024**3) == 0
    assert choose_compression_threads(6, 4, 32 * 1024**2) == 0
    assert choose_compression_threads(6, 4, None) == 1
    assert choose_compression_threads(6, 4, 1024**3) == 4


def test_native_object_inspection_matches_independent_hashes(binary: Path, tmp_path: Path) -> None:
    import hashlib

    import zstandard

    from endstone_endkeep.repository.native import NativeLogicalizer
    from endstone_endkeep.repository.objects import ObjectStore

    objects = ObjectStore(tmp_path, compression_level=6, compression_threads=0)
    native = NativeLogicalizer(binary, objects)
    chunks = [b"first" * 100000, b"second" * 200000]
    compressed = b"".join(zstandard.ZstdCompressor().compress(chunk) for chunk in chunks)
    path = tmp_path / "object.zst"
    path.write_bytes(compressed)
    expected = (
        hashlib.sha256(b"".join(chunks)).hexdigest(),
        hashlib.sha256(compressed).hexdigest(),
        sum(map(len, chunks)),
        len(compressed),
    )
    assert native.inspect_object(path, None) == expected
    assert objects._inspect_path(path) == expected
    for invalid in (b"", compressed[:-1], compressed + b"invalid trailing data"):
        path.write_bytes(invalid)
        with pytest.raises(RuntimeError):
            native.inspect_object(path, None)


@pytest.mark.parametrize("damage", ["missing", "short", "codec", "sidecar"])
def test_cache_cannot_commit_over_broken_history(binary: Path, tmp_path: Path, damage: str) -> None:
    import json

    native = Logicalizer(tmp_path, compression_level=6, compression_threads=1, native_binary=binary)
    native.logicalize(_raw_snapshot(tmp_path, "20261006-120000", [(b"a", b"original")]))
    manifest = native.manifests.load_current()
    assert manifest is not None and native.native.cache.database.is_dir()
    node = manifest.chain[0]
    path = native.objects.path_for(node.object.logical_sha256)
    if damage == "missing":
        path.unlink()
    elif damage == "short":
        path.write_bytes(b"short")
    elif damage == "sidecar":
        native.objects.path_for(node.sidecar.logical_sha256).unlink()
    else:
        path = native.manifests.manifests_root / "manifest-00000001.json"
        data = json.loads(path.read_text())
        data["chain"][0]["object"]["codec"] = "unknown"
        path.write_text(json.dumps(data))
    raw = _raw_snapshot(tmp_path, "20261006-120100", [(b"a", b"new")])
    with pytest.raises(RuntimeError):
        native.logicalize(raw)
    assert raw.is_dir()
    assert native.manifests.load_current().generation == 1


def test_native_offline_verify_does_not_use_sibling_work(binary: Path, tmp_path: Path) -> None:
    from endstone_endkeep.offline.cli import command_verify

    native = Logicalizer(tmp_path / "backup", compression_level=6, compression_threads=1, native_binary=binary)
    native.logicalize(_raw_snapshot(native.storage_root, "20261006-120000", [(b"a", b"one")]))
    native.logicalize(_raw_snapshot(native.storage_root, "20261006-120100", [(b"a", b"two")]))
    repo = tmp_path / "repo"
    native.repo_root.rename(repo)
    (tmp_path / "work").write_text("unrelated")
    assert command_verify(repo, native_binary=binary) == 0
    assert (tmp_path / "work").read_text() == "unrelated"


def test_native_unicode_paths(binary: Path, tmp_path: Path) -> None:
    import shutil

    from endstone_endkeep.offline.cli import command_restore, command_verify

    # Build fixture at an ASCII path using the independent reference, then move
    # RAW into a path with characters outside common Windows ANSI codepages.
    seed = tmp_path / "seed"
    raw = _raw_snapshot(seed, "20261006-120000", [(b"a", b"one")])
    storage = tmp_path / "\u5907\u4efd-\U0001f30d-\u0416"
    target = storage / "raw" / raw.name
    target.parent.mkdir(parents=True)
    shutil.move(raw, target)
    native = Logicalizer(storage, compression_level=6, compression_threads=1, native_binary=binary)
    native.logicalize(target)
    assert command_verify(native.repo_root, native_binary=binary) == 0
    destination = tmp_path / "\u6062\u590d-\U0001f30d"
    assert command_restore(native.repo_root, destination, None, native_binary=binary) == 0
    # Reopen through native scan; independent Amulet reader need not support Unicode.
    assert native.native.run(["--scan", str(destination / "db")], None)["records"] == 1


def test_windows_fanin_bounds_quoted_command_length() -> None:
    import subprocess
    from pathlib import PureWindowsPath

    from endstone_endkeep.repository.native import windows_fanin

    root = PureWindowsPath("C:/Users/Developer/Long Project Directory") / ("x" * 75) / ("y" * 44) / "backups"
    paths = [root / "repo" / "objects" / "00" / (f"{i:064x}.zst") for i in range(129)]
    fanin = windows_fanin(128, paths)
    assert 2 <= fanin < 128
    arguments = [
        "endkeep-replay.exe",
        "--restore-profile",
        str(root / "exports" / "snapshot" / "db"),
        "4194304",
        "fast",
    ]
    arguments += list(map(str, paths[: fanin + 1]))
    assert len(subprocess.list2cmdline(arguments).encode("utf-16-le")) // 2 + 1 <= 32767


def test_index_upgrade_skip_and_fallback(binary: Path, tmp_path: Path, monkeypatch) -> None:
    native = Logicalizer(tmp_path, compression_level=6, compression_threads=1, native_binary=binary)
    assert native.native and native.native.cache
    index = native.native.cache.root / "ranges.idx"
    original = native.native.run
    calls = []

    def track(args, cancel):
        if args[0].startswith("--logicalize"):
            calls.append(args[0])
        result = original(args, cancel)
        if "skipped_records" in result:
            calls.append(result["skipped_records"])
        return result

    monkeypatch.setattr(native.native, "run", track)

    def process(i, state):
        calls.clear()
        native.logicalize(_raw_snapshot(tmp_path, f"20261006-12{i:02d}00", state))
        manifest = native.manifests.load_current()
        assert manifest and list(native.reader.iter_state(manifest)) == state
        assert index.is_file()

    records = [(i.to_bytes(2, "big"), b"value") for i in range(800)]
    process(0, records)
    index.unlink()  # A pre-index latest-state cache.
    process(1, records)
    assert calls == ["--logicalize-linked-cache", 0]
    old = index.read_bytes()
    # Delete a whole interval, change the final old key and append a new one.
    changed = records[:256] + records[512:-1] + [(records[-1][0], b""), (b"\xff", b"tail")]
    process(2, changed)
    assert calls == ["--logicalize-linked-cache", 512]
    index.write_bytes(old)  # Valid index for a different repository tail.
    process(3, records)
    assert calls[-2:] == ["--logicalize-linked", 0]
    index.write_bytes(index.read_bytes()[:-1])
    process(4, [])
    assert calls[-2:] == ["--logicalize-linked", 0]
    process(5, [(b"", b"")])
    process(6, [(b"", b"")])
    assert calls == ["--logicalize-linked-cache", 1]


def test_recovery_does_not_truncate_linked_raw_tables(binary: Path, tmp_path: Path) -> None:
    import subprocess

    from endstone_endkeep.staging.clone import clone_world

    raw = _raw_snapshot(tmp_path, "20261006-120000", [(b"a", b"value")])
    db = raw / "level/db"
    # Simulate obsolete tables whose numbers are about to be reused by WAL recovery.
    markers = []
    for number in range(1, 32):
        table = db / f"{number:06d}.ldb"
        if not table.exists():
            table.write_bytes(b"obsolete")
            markers.append(table)
    work = clone_world(raw, "level", tmp_path / "work", "snapshot", link_tables=True) / "db"
    assert all(table.samefile(work / table.name) for table in markers)
    assert not (db / "CURRENT").samefile(work / "CURRENT")
    subprocess.run([binary, "--scan", work], check=True)
    assert any((work / table.name).is_file() and not table.samefile(work / table.name) for table in markers)
    assert all(table.read_bytes() == b"obsolete" for table in markers)


def test_table_link_falls_back_to_copy(tmp_path: Path, monkeypatch) -> None:
    from endstone_endkeep.staging.clone import clone_world

    source = tmp_path / "raw/level/db/000123.sst"
    source.parent.mkdir(parents=True)
    source.write_bytes(b"table")
    attempts = []

    def unavailable(path, target):
        attempts.append(path)
        raise OSError("hard links unavailable")

    monkeypatch.setattr(os, "link", unavailable)
    for snapshot, enabled in [("python", False), ("native", True)]:
        world = clone_world(tmp_path / "raw", "level", tmp_path / "work", snapshot, link_tables=enabled)
        copy = world / "db" / source.name
        assert copy.read_bytes() == source.read_bytes()
        assert not source.samefile(copy)
    assert attempts == [source]
