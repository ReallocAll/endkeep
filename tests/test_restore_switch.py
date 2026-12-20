import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from endstone_endkeep.repository.catalog import restore_raw
from endstone_endkeep.restore import Restore
from tests.standalone_fixture import add_raw
from tests.test_controller import controller, result, wait_closed


@pytest.mark.parametrize("mode", ["keep", "overwrite", "cancel", "crash", "interrupted", "blocked", "compressed"])
def test_switch_at_process_exit(tmp_path, mode):
    if not os.getenv("ENDKEEP_NATIVE_REPLAY"):
        pytest.skip("native bundle required")
    binary = Path(os.environ["ENDKEEP_NATIVE_REPLAY"]).resolve()
    storage = tmp_path / "backups"
    key = "20261006-120000"
    add_raw(storage, key, [(b"a", b"1")], b"backup")
    worlds = tmp_path / "worlds"
    live = worlds / "Live world"
    shutil.copytree(storage / "raw" / key / "level", live)
    switch = Restore(worlds, binary)
    service = controller(storage, binary, restore=switch)
    try:
        assert result(service)["kind"] == "startup"
        if mode == "compressed":
            assert service.start_maintenance("FULL")
            assert result(service)["kind"] == "maintenance"
        assert service.start_restore(key, live.name, mode != "overwrite")
        prepared = result(service)
        assert prepared["kind"] == "restore", prepared
        (live / "level.dat").write_bytes(b"final")
        if mode == "cancel":
            switch.arm(prepared["mutation"])
            service.discard_restore()
            assert result(service)["kind"] == "discard"
            assert not switch.work.exists()
            assert (live / "level.dat").read_bytes() == b"final"
            return
    finally:
        service.close()
        wait_closed(service)
    child = subprocess.run(
        [
            sys.executable,
            "-c",
            """
from pathlib import Path
import os, sys, json
from endstone_endkeep.restore import Restore
s=Restore(Path(sys.argv[1]),Path(sys.argv[2]))
s.arm(json.loads(s.plan.read_text()))
if sys.argv[3]!='interrupted': s.permit_exit()
# Windows _exit still runs DLL detach callbacks. Kill this test child
# without normal runtime cleanup on both platforms.
if sys.argv[3]=='crash': os.kill(os.getpid(),9)
if sys.argv[3]=='blocked': (s.work/'old'/'Live world').mkdir()
""",
            str(worlds),
            str(binary),
            mode,
        ],
        check=mode != "crash",
        timeout=30,
    )
    if mode == "crash":
        assert child.returncode == (9 if os.name == "nt" else -9)
    if mode == "blocked":
        (switch.work / "old" / live.name).rmdir()
    service = controller(storage, binary, restore=Restore(worlds, binary))
    try:
        assert result(service)["kind"] == "startup"
        report = service.restore_result
        if mode in ("crash", "interrupted", "blocked"):
            assert report["key"] == ("interrupted" if mode == "interrupted" else "switchFailed")
            assert (live / "level.dat").read_bytes() == b"final"
        else:
            assert report["key"] == "restored", report
            assert (live / "level.dat").read_bytes() == b"backup"
            if mode == "overwrite":
                assert len(service.rows) == 1
            else:
                saved = report["saved"]
                assert len(service.rows) == 2 and not service.rows[-1]["pinned"]
                restore_raw(storage / "raw" / saved, tmp_path / "check")
                assert (tmp_path / "check" / "level.dat").read_bytes() == b"final"
                assert service.start_maintenance("FULL")
                assert not result(service)["maintenance"]["failures"]
                assert service.start_export(saved)
                exported = result(service)
                assert (Path(exported["export"]["destination"]) / "level.dat").read_bytes() == b"final"
        assert not switch.work.exists()
    finally:
        service.close()
        wait_closed(service)


def test_partial_preparation_never_switches(tmp_path):
    restore = Restore(tmp_path, tmp_path / "engine")
    restore.work.mkdir()
    (restore.work / "preparing").write_bytes(b"EndKeep")
    (restore.work / "plan.tmp").write_text("{")
    assert restore.finish(None) == dict(key="interrupted")
    assert not restore.work.exists()


def test_failed_import_preserves_previous_world(tmp_path):
    import json
    from types import SimpleNamespace

    from endstone_endkeep.restore import identity

    restore = Restore(tmp_path, tmp_path / "engine")
    live = tmp_path / "test"
    old = restore.work / "old" / live.name
    for path in (live, old):
        (path / "db").mkdir(parents=True)
        (path / "db" / "CURRENT").touch()
        (path / "level.dat").write_bytes(b"save")
    service = SimpleNamespace(
        storage_root=tmp_path,
        health=SimpleNamespace(require_healthy=lambda: None),
        queue=SimpleNamespace(free_space_allows=lambda _: False),
    )
    restore.plan.write_text(
        json.dumps(
            dict(
                name=live.name,
                token="a" * 32,
                storage=str(tmp_path.resolve()),
                keep=True,
                before=identity(old),
                after=identity(live),
                snapshot="42",
            )
        )
    )
    with pytest.raises(OSError, match="Insufficient space"):
        restore.finish(service)
    assert (old / "level.dat").read_bytes() == b"save"
    assert (live / "level.dat").read_bytes() == b"save"
