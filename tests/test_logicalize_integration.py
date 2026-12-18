from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path, PurePosixPath

import pytest

from endstone_endkeep.bds.model import SnapshotEntry, SnapshotManifest
from endstone_endkeep.logical.amulet_reader import write_fresh_leveldb
from endstone_endkeep.repository.logicalize import Logicalizer
from endstone_endkeep.repository.mutation import SnapshotMutator
from endstone_endkeep.repository.reader import RepositoryReader
from endstone_endkeep.repository.recovery import StartupRecovery
from endstone_endkeep.repository.verify import RepositoryVerifier
from endstone_endkeep.staging.metadata import load_raw_snapshot
from endstone_endkeep.staging.raw import RawSnapshotStore


def _raw_snapshot(
    storage: Path,
    snapshot_id: str,
    state: list[tuple[bytes, bytes]],
    *,
    captured_at: str = "2026-10-06T12:00:00+08:00",
) -> Path:
    raw = storage / "raw" / snapshot_id
    world = raw / "level"
    db = world / "db"
    write_fresh_leveldb(db, state)
    (world / "level.dat").write_bytes(f"sidecar-{snapshot_id}".encode())
    (world / "levelname.txt").write_bytes(b"test")

    files = []
    total = 0
    for path in sorted(world.rglob("*")):
        if path.is_file():
            relative = path.relative_to(raw).as_posix()
            size = path.stat().st_size
            files.append({"path": relative, "snapshot_bytes": size})
            total += size

    raw.mkdir(parents=True, exist_ok=True)
    (raw / "snapshot.json").write_text(
        json.dumps(
            {
                "schema": 1,
                "id": snapshot_id,
                "captured_at": captured_at,
                "scheduled_for": None,
                "world_name": "level",
                "files": files,
                "total_bytes": total,
            }
        ),
        encoding="utf-8",
    )
    load_raw_snapshot(raw)
    return raw


def test_base_then_two_deltas(tmp_path: Path) -> None:
    storage = tmp_path / "backups"
    logicalizer = Logicalizer(storage, compression_level=6, compression_threads=1)

    state_a = [(b"a", b"1"), (b"b", b"2")]
    state_b = [(b"b", b"2"), (b"c", b"3")]
    state_c = [(b"b", b"changed"), (b"c", b"3"), (b"d", b"4")]

    logicalizer.logicalize(_raw_snapshot(storage, "20261006-120000", state_a))
    logicalizer.logicalize(_raw_snapshot(storage, "20261006-163000", state_b))
    logicalizer.logicalize(_raw_snapshot(storage, "20261006-203000", state_c))

    manifest = logicalizer.manifests.load_current()
    assert manifest is not None
    assert [node.type for node in manifest.chain] == ["base", "delta", "delta"]
    assert [node.snapshot for node in manifest.chain] == [
        "20261006-120000",
        "20261006-163000",
        "20261006-203000",
    ]

    reader = RepositoryReader(logicalizer.objects)
    assert list(reader.iter_state(manifest)) == state_c
    assert not (storage / "raw" / "20261006-120000").exists()
    assert not (storage / "raw" / "20261006-163000").exists()
    assert not (storage / "raw" / "20261006-203000").exists()


def test_rejects_raw_older_than_repository_tail(tmp_path: Path) -> None:
    storage = tmp_path / "backups"
    logicalizer = Logicalizer(storage, compression_level=6, compression_threads=1)

    logicalizer.logicalize(
        _raw_snapshot(
            storage,
            "20261006-163000",
            [(b"a", b"newer")],
            captured_at="2026-10-06T16:30:00+08:00",
        )
    )
    older = _raw_snapshot(
        storage,
        "20261006-120000",
        [(b"a", b"older")],
        captured_at="2026-10-06T12:00:00+08:00",
    )

    with pytest.raises(ValueError, match="not newer than repository tail"):
        logicalizer.logicalize(older)

    manifest = logicalizer.manifests.load_current()
    assert manifest is not None
    assert [node.snapshot for node in manifest.chain] == ["20261006-163000"]
    assert older.exists()


@pytest.mark.parametrize("use_native", [False, True], ids=["python", "native"])
def test_same_second_captures_survive_maintenance_and_restart(tmp_path: Path, use_native: bool) -> None:
    binary = None
    if use_native:
        executable = os.environ.get("ENDKEEP_NATIVE_REPLAY")
        if not executable:
            pytest.skip("set ENDKEEP_NATIVE_REPLAY to native engine executable")
        binary = Path(executable)

    storage = tmp_path / "backups"
    logicalizer = Logicalizer(storage, compression_level=6, compression_threads=1, native_binary=binary)
    captured = datetime(2026, 10, 6, 12, 0, 0)
    base = "20261006-120000"

    def capture(value: bytes) -> Path:
        source = tmp_path / value.decode()
        world = source / "level"
        write_fresh_leveldb(world / "db", [(b"a", value)])
        (world / "level.dat").write_bytes(value)
        entries = tuple(
            SnapshotEntry(PurePosixPath(path.relative_to(source).as_posix()), path.stat().st_size)
            for path in sorted(world.rglob("*"))
            if path.is_file()
        )
        raw_store = RawSnapshotStore(storage, source)
        return raw_store.publish(raw_store.stage(SnapshotManifest("level", entries), scheduled_for=None, now=captured))

    first = capture(b"first")
    assert first.name == base
    logicalizer.logicalize(first)
    assert not first.exists()

    second = capture(b"second")
    assert second.name == f"{base}-01"
    report = StartupRecovery(storage, logicalizer.manifests, logicalizer.objects).run()
    assert report.removed_committed_raw == 0
    assert report.pending_raw == (second.name,)
    assert second.is_dir()
    logicalizer.logicalize(second)

    third = capture(b"third")
    assert third.name == f"{base}-02"
    logicalizer.logicalize(third)
    manifest = logicalizer.manifests.load_current()
    assert manifest is not None
    SnapshotMutator(logicalizer.manifests, logicalizer.objects, native=logicalizer.native).delete(manifest, second.name)

    fourth = capture(b"fourth")
    assert fourth.name == f"{base}-03"
    logicalizer.logicalize(fourth)

    manifest = logicalizer.manifests.load_current()
    assert manifest is not None
    assert [node.snapshot for node in manifest.chain] == [first.name, third.name, fourth.name]
    reader = RepositoryReader(logicalizer.objects)
    for raw, value in [(first, b"first"), (third, b"third"), (fourth, b"fourth")]:
        assert list(reader.iter_state(manifest, snapshot=raw.name)) == [(b"a", value)]
    verifier = RepositoryVerifier(logicalizer.manifests, logicalizer.objects, native=logicalizer.native)
    assert verifier.verify(deep=True).snapshots == 3


def test_snapshot_id_allocation_preserves_order_with_pending_gaps(tmp_path: Path) -> None:
    store = RawSnapshotStore(tmp_path / "backups", tmp_path / "worlds")
    store.prepare()
    captured = datetime(2026, 10, 6, 12, 0, 0)
    base = "20261006-120000"
    (store.raw_root / base).mkdir()
    (store.incoming_root / f"{base}-02").mkdir()

    assert store.allocate_snapshot_id(captured) == f"{base}-03"

    (store.raw_root / f"{base}-99").mkdir()
    with pytest.raises(RuntimeError, match="too many snapshot-id collisions"):
        store.allocate_snapshot_id(captured)
