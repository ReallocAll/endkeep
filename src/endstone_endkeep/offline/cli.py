from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import time

try:
    import tomllib
except ImportError:
    tomllib = None
from collections.abc import Callable, Sequence
from pathlib import Path

from ..logical.amulet_reader import iter_visible_state, write_fresh_leveldb
from ..logical.merge import hash_state
from ..logical.sidecar import extract_sidecar
from ..repository.catalog import Catalog, restore_raw
from ..repository.gc import referenced_object_hashes
from ..repository.lock import RepositoryLock
from ..repository.manifest import ManifestStore, RepositoryManifest, SnapshotNode
from ..repository.mutation import SnapshotMutator
from ..repository.native import (
    DEFAULT_RESTORE_PROFILE,
    RESTORE_PROFILES,
    discover_native_binary,
    validate_restore_profile,
)
from ..repository.objects import ObjectMetadata, ObjectStore
from ..repository.reader import RepositoryReader
from ..repository.verify import RepositoryVerifier


def _runtime(repo: Path) -> tuple[ManifestStore, ObjectStore, RepositoryReader]:
    objects = ObjectStore(repo, compression_level=6, compression_threads=1)
    manifests = ManifestStore(repo)
    return manifests, objects, RepositoryReader(objects)


def _load_manifest(manifests: ManifestStore) -> RepositoryManifest:
    manifest = manifests.load_current()
    if manifest is None:
        raise RuntimeError("repository is empty")
    return manifest


def _resolve_node(manifest: RepositoryManifest, snapshot: str | None) -> SnapshotNode:
    if snapshot is None or snapshot == "latest":
        return manifest.chain[-1]
    for node in manifest.chain:
        if node.snapshot == snapshot:
            return node
    raise KeyError(f"snapshot not found: {snapshot}")


class _Progress:
    def __init__(self, total, desc):
        self.total = total
        self.desc = desc
        self.n = 0
        self.last = 0.0

    def update(self, amount):
        self.n += amount
        now = time.monotonic()
        if self.n >= self.total or (sys.stderr.isatty() and now - self.last >= 0.25):
            self.last = now
            percent = min(100, 100 * self.n // max(1, self.total))
            print(f"{self.desc}: {percent}%", file=sys.stderr, end="\r" if sys.stderr.isatty() else "\n", flush=True)

    def close(self):
        if sys.stderr.isatty():
            print(file=sys.stderr)


def _new_progress_bar(*, total, desc, unit, unit_scale=False):
    return _Progress(total, desc)


def _progress_write(message: str) -> None:
    print(message, file=sys.stderr)


def _stage(index: int, total: int, message: str) -> None:
    print(f"[{index}/{total}] {message}", file=sys.stderr)


def _stage_done() -> None:
    print("done", file=sys.stderr)


def _verbose(message: str, *, enabled: bool) -> None:
    if enabled:
        _progress_write(f"  {message}")


def _unique_referenced_objects(manifest: RepositoryManifest) -> list[ObjectMetadata]:
    result: list[ObjectMetadata] = []
    checked: set[str] = set()
    for node in manifest.chain:
        for metadata in (node.object, node.sidecar):
            if metadata.logical_sha256 in checked:
                continue
            checked.add(metadata.logical_sha256)
            result.append(metadata)
    return result


def _restore_dependencies(
    manifest: RepositoryManifest,
    target: SnapshotNode,
) -> list[tuple[SnapshotNode, str, ObjectMetadata]]:
    target_index = next(index for index, node in enumerate(manifest.chain) if node.snapshot == target.snapshot)
    result: list[tuple[SnapshotNode, str, ObjectMetadata]] = []
    checked: set[str] = set()

    for node in manifest.chain[: target_index + 1]:
        metadata = node.object
        if metadata.logical_sha256 in checked:
            continue
        checked.add(metadata.logical_sha256)
        result.append((node, node.type.upper(), metadata))

    if target.sidecar.logical_sha256 not in checked:
        result.append((target, "SIDECAR", target.sidecar))

    return result


def _verify_restore_dependencies(
    manifest: RepositoryManifest,
    objects: ObjectStore,
    target: SnapshotNode,
    *,
    verbose: bool,
    show_progress: bool,
    cancel_check: Callable[[], None] | None = None,
) -> None:
    """Deep-verify only the immutable objects required to restore one snapshot."""

    manifest.validate_chain()
    required = _restore_dependencies(manifest, target)
    bar = None
    if show_progress:
        _stage(1, 5, "Verifying required objects")
        bar = _new_progress_bar(
            total=len(required),
            desc="Verifying objects",
            unit="obj",
        )

    try:
        for node, role, metadata in required:
            started = time.perf_counter()
            _verbose(
                f"{role} snapshot={node.snapshot} object={metadata.logical_sha256} "
                f"logical_bytes={metadata.logical_bytes} compressed_bytes={metadata.compressed_bytes}",
                enabled=verbose,
            )
            objects.verify(metadata, cancel_check=cancel_check)
            if bar is not None:
                bar.update(1)
            _verbose(
                f"verified object={metadata.logical_sha256[:16]} elapsed={time.perf_counter() - started:.3f}s",
                enabled=verbose,
            )
    finally:
        if bar is not None:
            bar.close()


def command_mutation(
    repo: Path,
    operation: str,
    snapshot: str,
    *,
    yes: bool = False,
    native_binary: Path | None = None,
) -> int:
    manifests, objects, reader = _runtime(repo)
    with RepositoryLock(repo):
        manifest = _load_manifest(manifests)
        snapshot = Catalog.resolve(Catalog(repo).rows(manifest), snapshot)["snapshot"]
        index = reader._index_of(manifest, snapshot)
        if operation == "delete":
            if len(manifest.chain) == 1:
                raise ValueError("cannot delete the only recovery point")
            removed = (snapshot,)
            if index == 0:
                detail = f"replace BASE with {manifest.chain[1].snapshot}"
            elif index == len(manifest.chain) - 1:
                detail = "remove tail DELTA"
            else:
                detail = f"bridge DELTA {manifest.chain[index - 1].snapshot} -> {manifest.chain[index + 1].snapshot}"
        elif operation == "rollover":
            if index == 0:
                raise ValueError("selected snapshot is already the BASE")
            pins = Catalog(repo).pins
            removed = tuple(node.snapshot for node in manifest.chain[:index] if node.snapshot not in pins)
            detail = f"keep pinned backups; discard {len(removed)} earlier recovery point(s)"
        else:
            raise ValueError(f"unknown repository mutation: {operation}")

        print(f"EndKeep offline {operation}")
        print(f"repository={repo} generation={manifest.generation} snapshots={len(manifest.chain)}")
        print(f"target={snapshot} type={manifest.chain[index].type.upper()}")
        print(f"plan={detail}")
        print(f"unavailable_after_commit={', '.join(removed)}")
        print("GC=not requested (unreferenced objects remain on disk)")
        if not yes:
            if not sys.stdin.isatty():
                raise RuntimeError("mutation requires interactive confirmation or explicit --yes")
            try:
                answer = input("Type 'yes' to commit this repository mutation: ")
            except EOFError:
                answer = ""
            if answer != "yes":
                print("ABORTED (no changes committed)")
                return 1

        # Cleanup is part of the confirmed transaction, never the preview.
        # HEAD remains authoritative if a prior commit was interrupted.
        manifests.discard_unpublished()
        native = None
        if native_binary is not None:
            from ..repository.native import NativeLogicalizer

            native = NativeLogicalizer(native_binary, objects)
        mutator = SnapshotMutator(manifests, objects, native=native)
        if operation == "delete":
            updated = mutator.delete(manifest, snapshot)
        else:
            updated = mutator.rollover(manifest, snapshot)

        referenced = referenced_object_hashes(updated)
        all_objects = {path.stem for path in objects.objects_root.glob("*/*.zst")}
        orphans = len(all_objects - referenced)

    print("COMMITTED")
    print(f"operation={operation} generation={manifest.generation}->{updated.generation}")
    print(
        f"snapshots={len(manifest.chain)}->{len(updated.chain)} "
        f"base={updated.chain[0].snapshot} tail={updated.chain[-1].snapshot}"
    )
    print(f"unavailable={', '.join(removed)}")
    print(f"orphan_objects={orphans} GC=not_run")
    return 0


def _rows(repo):
    with RepositoryLock(repo):
        manifest = ManifestStore(repo).load_current()
        rows = Catalog(repo).rows(manifest)
        return manifest.generation if manifest else None, rows


def _display(row):
    pin = "* " if row["pinned"] else ""
    date = row["captured_at"][:16].replace("T", " ")
    return f"#{row['number']}  {date}  {row['world_name']}  {pin}{row['name']}".rstrip()


def command_list(repo: Path, *, as_json: bool) -> int:
    generation, rows = _rows(repo)
    if as_json:
        print(json.dumps({"generation": generation, "snapshots": rows}, indent=2))
    else:
        for row in reversed(rows):
            print(_display(row), row["snapshot"])
    return 0


def command_verify(
    repo: Path,
    *,
    verbose: bool = False,
    show_progress: bool = False,
    native_binary: Path | None = None,
) -> int:
    manifests, objects, _reader = _runtime(repo)
    with RepositoryLock(repo):
        manifest = _load_manifest(manifests)

        if show_progress:
            print("EndKeep repository verification", file=sys.stderr)
            print(f"Repository: {repo}", file=sys.stderr)
            print(f"Generation: {manifest.generation}", file=sys.stderr)
            print(f"Snapshots: {len(manifest.chain)}", file=sys.stderr)
            print(file=sys.stderr)
            _stage(1, 2, "Verifying objects")

        unique_objects = _unique_referenced_objects(manifest)
        object_bar = (
            _new_progress_bar(
                total=len(unique_objects),
                desc="Verifying objects",
                unit="obj",
            )
            if show_progress
            else None
        )
        object_started: dict[str, float] = {}
        object_completed: set[str] = set()
        state_bar = None
        state_snapshot: str | None = None
        state_started = 0.0
        state_stage_printed = False

        def on_object(
            node: SnapshotNode,
            role: str,
            metadata: ObjectMetadata,
            current: int,
            total: int,
        ) -> None:
            key = metadata.logical_sha256
            if current == 0:
                object_started[key] = time.perf_counter()
                _verbose(
                    f"{role} snapshot={node.snapshot} object={key} "
                    f"logical_bytes={metadata.logical_bytes} compressed_bytes={metadata.compressed_bytes}",
                    enabled=verbose,
                )
            if current >= total and key not in object_completed:
                object_completed.add(key)
                if object_bar is not None:
                    object_bar.update(1)
                _verbose(
                    f"verified object={key[:16]} elapsed={time.perf_counter() - object_started.pop(key):.3f}s",
                    enabled=verbose,
                )

        def on_state(node: SnapshotNode, current: int, total: int) -> None:
            nonlocal state_bar, state_snapshot, state_started, state_stage_printed
            if state_snapshot != node.snapshot:
                if state_bar is not None:
                    state_bar.close()
                if show_progress and not state_stage_printed:
                    if object_bar is not None:
                        object_bar.close()
                    print(file=sys.stderr)
                    _stage(2, 2, "Verifying logical states")
                    state_stage_printed = True
                state_snapshot = node.snapshot
                state_started = time.perf_counter()
                _verbose(
                    f"{node.type.upper()} snapshot={node.snapshot} records={node.records} "
                    f"value_bytes={node.value_bytes} state_sha256={node.state_sha256}",
                    enabled=verbose,
                )
                state_bar = (
                    _new_progress_bar(
                        total=total,
                        desc=node.snapshot,
                        unit="rec",
                        unit_scale=True,
                    )
                    if show_progress
                    else None
                )

            if state_bar is not None and current > state_bar.n:
                state_bar.update(current - int(state_bar.n))
            if current >= total:
                if state_bar is not None:
                    state_bar.close()
                    state_bar = None
                _verbose(
                    f"verified state={node.snapshot} elapsed={time.perf_counter() - state_started:.3f}s",
                    enabled=verbose,
                )

        try:
            native = None
            if native_binary is not None:
                from ..repository.native import NativeLogicalizer

                native = NativeLogicalizer(native_binary, objects)
            report = RepositoryVerifier(manifests, objects, native=native).verify(
                deep=True,
                object_progress=on_object if show_progress or verbose else None,
                state_progress=on_state if show_progress or verbose else None,
            )
        finally:
            if object_bar is not None:
                object_bar.close()
            if state_bar is not None:
                state_bar.close()

    print("PASS")
    print(
        f"generation={report.generation} snapshots={report.snapshots} "
        f"objects={report.referenced_objects} orphans={report.orphan_objects}"
    )
    return 0


def command_restore(
    repo: Path,
    destination: Path,
    snapshot: str | None,
    *,
    verbose: bool = False,
    show_progress: bool = False,
    preflight: Callable[[SnapshotNode], None] | None = None,
    space_guard: Callable[[], None] | None = None,
    progress: Callable[[int, int], None] | None = None,
    cancel_check: Callable[[], None] | None = None,
    native_binary: Path | None = None,
    native_fanin: int | None = None,
    profile: str | None = None,
) -> int:
    validate_restore_profile(profile, native_binary is not None)
    if cancel_check is not None:
        cancel_check()
    if destination.exists():
        raise FileExistsError(f"restore destination already exists: {destination}")

    manifests, objects, reader = _runtime(repo)
    native = None
    if native_binary is not None:
        from ..repository.native import NativeLogicalizer

        native = NativeLogicalizer(native_binary, objects, fanin=native_fanin)
    with RepositoryLock(repo):
        manifest = _load_manifest(manifests)
        node = _resolve_node(manifest, snapshot)
        if preflight is not None:
            preflight(node)

        if show_progress:
            print("EndKeep restore", file=sys.stderr)
            print(f"Snapshot: {node.snapshot}", file=sys.stderr)
            print(f"Captured: {node.captured_at}", file=sys.stderr)
            print(f"World: {node.world_name}", file=sys.stderr)
            print(f"Destination: {destination}", file=sys.stderr)
            print(
                f"Restore profile: {profile or DEFAULT_RESTORE_PROFILE if native_binary else 'legacy'}", file=sys.stderr
            )
            print(f"Records: {node.records}", file=sys.stderr)
            print(file=sys.stderr)

        _verify_restore_dependencies(
            manifest,
            objects,
            node,
            verbose=verbose,
            show_progress=show_progress,
            cancel_check=cancel_check,
        )

        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.mkdir()
        try:
            started = time.perf_counter()
            if show_progress:
                print(file=sys.stderr)
                _stage(2, 5, "Restoring SIDECAR")
            with objects.open_logical(node.sidecar) as stream:
                sidecar = extract_sidecar(stream, destination, strip_prefix=node.world_name, cancel_check=cancel_check)
            _verbose(
                f"SIDECAR files={sidecar.files} bytes={sidecar.bytes} elapsed={time.perf_counter() - started:.3f}s",
                enabled=verbose,
            )
            if show_progress:
                _stage_done()

            if space_guard is not None:
                space_guard()
            state = reader.iter_state(manifest, snapshot=node.snapshot, cancel_check=cancel_check)
            if show_progress:
                print(file=sys.stderr)
                _stage(3, 5, "Rebuilding LevelDB")
            started = time.perf_counter()
            rebuild_bar = (
                _new_progress_bar(
                    total=node.records,
                    desc="Rebuilding LevelDB",
                    unit="rec",
                    unit_scale=True,
                )
                if show_progress
                else None
            )
            completed_records = 0

            def on_written(amount: int) -> None:
                nonlocal completed_records
                if cancel_check is not None:
                    cancel_check()
                completed_records += amount
                if rebuild_bar is not None:
                    rebuild_bar.update(amount)
                if progress is not None:
                    progress(completed_records, node.records)
                if space_guard is not None:
                    space_guard()

            callback_enabled = (
                rebuild_bar is not None or progress is not None or space_guard is not None or cancel_check is not None
            )
            try:
                if native_binary is None:
                    records, value_bytes = write_fresh_leveldb(
                        destination / "db",
                        state,
                        progress=on_written if callback_enabled else None,
                    )
                else:

                    def native_checkpoint() -> None:
                        if cancel_check is not None:
                            cancel_check()
                        if space_guard is not None:
                            space_guard()

                    index = reader._index_of(manifest, node.snapshot)
                    prefix = RepositoryManifest(manifest.generation, manifest.chain[: index + 1])
                    assert native is not None
                    result = native.restore_database(
                        destination / "db", prefix, profile=profile, cancel_check=native_checkpoint
                    )
                    records, value_bytes = result["records"], result["value_bytes"]
                    on_written(records)
            finally:
                if rebuild_bar is not None:
                    rebuild_bar.close()
            _verbose(
                f"rebuilt records={records} value_bytes={value_bytes} elapsed={time.perf_counter() - started:.3f}s",
                enabled=verbose,
            )
            if records != node.records or value_bytes != node.value_bytes:
                raise RuntimeError(
                    f"restored DB stats mismatch: records={records}/{node.records} "
                    f"value_bytes={value_bytes}/{node.value_bytes}"
                )

            if show_progress:
                print(file=sys.stderr)
                _stage(4, 5, "Verifying restored LevelDB")
            started = time.perf_counter()
            verify_bar = (
                _new_progress_bar(
                    total=node.records,
                    desc="Verifying LevelDB",
                    unit="rec",
                    unit_scale=True,
                )
                if show_progress
                else None
            )

            def on_verified(amount: int) -> None:
                if cancel_check is not None:
                    cancel_check()
                if verify_bar is not None:
                    verify_bar.update(amount)

            try:
                if native_binary is None:
                    with iter_visible_state(destination / "db") as reopened:
                        reopened_stats = hash_state(
                            reopened,
                            progress=on_verified if verify_bar is not None or cancel_check is not None else None,
                        )
                else:
                    from ..logical.merge import StateStats

                    scanned = native.run(["--scan", str(destination / "db")], native_checkpoint)
                    reopened_stats = StateStats(scanned["records"], scanned["value_bytes"], scanned["sha256"])
                    on_verified(node.records)
            finally:
                if verify_bar is not None:
                    verify_bar.close()
            _verbose(
                f"verified records={reopened_stats.records} value_bytes={reopened_stats.value_bytes} "
                f"state_sha256={reopened_stats.sha256} elapsed={time.perf_counter() - started:.3f}s",
                enabled=verbose,
            )
            if (
                reopened_stats.sha256 != node.state_sha256
                or reopened_stats.records != node.records
                or reopened_stats.value_bytes != node.value_bytes
            ):
                raise RuntimeError(
                    f"restored world state digest mismatch: {reopened_stats.sha256} != {node.state_sha256}"
                )

            if show_progress:
                print(file=sys.stderr)
                _stage(5, 5, "Flushing restored world")
            started = time.perf_counter()
            if cancel_check is not None:
                cancel_check()
            _fsync_tree(destination, cancel_check=cancel_check)
            _verbose(
                f"fsync destination={destination} elapsed={time.perf_counter() - started:.3f}s",
                enabled=verbose,
            )
            if show_progress:
                _stage_done()
        except Exception:
            shutil.rmtree(destination, ignore_errors=True)
            raise

    if not show_progress:
        return 0
    print("RESTORED")
    print(
        f"snapshot={node.snapshot} world={node.world_name} records={node.records} "
        f"state_sha256={node.state_sha256} destination={destination}"
    )
    return 0


def _fsync_tree(root: Path, *, cancel_check: Callable[[], None] | None = None) -> None:
    directories: list[Path] = []
    for current, _dirnames, filenames in os.walk(root):
        current_path = Path(current)
        directories.append(current_path)
        for filename in filenames:
            if cancel_check is not None:
                cancel_check()
            # Windows' CRT _commit needs a writable handle to flush file data.
            # Do not skip fsync: failed flushes must abort recovery.
            flags = os.O_RDWR if os.name == "nt" else os.O_RDONLY
            fd = os.open(current_path / filename, flags)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
    for directory in reversed(directories):
        if cancel_check is not None:
            cancel_check()
        _fsync_directory(directory)
    _fsync_directory(root.parent)


def _fsync_directory(path: Path) -> None:
    flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
    try:
        fd = os.open(path, flags)
    except OSError:
        if os.name == "posix":
            raise
        return
    try:
        try:
            os.fsync(fd)
        except OSError:
            if os.name == "posix":
                raise
    finally:
        os.close(fd)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="endkeep.py",
        description="Offline EndKeep repository verification, restore, and snapshot management tool.",
    )
    parser.add_argument(
        "--repo",
        type=Path,
        default=None,
        help="Repository path (default: discover plugins/endkeep/config.toml, otherwise backups/repo)",
    )
    parser.add_argument(
        "--native-binary",
        type=Path,
        default=None,
        help="Override the bundled native data engine",
    )
    subparsers = parser.add_subparsers(dest="command")

    list_parser = subparsers.add_parser("list", help="List backups")
    list_parser.add_argument("--json", action="store_true", help="Emit machine-readable JSON")

    verify_parser = subparsers.add_parser("verify", help="Deep-verify objects and logical state digests")
    verify_parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Show object, BASE/DELTA, byte-count, and timing details",
    )

    restore_parser = subparsers.add_parser("restore", help="Restore a snapshot into a fresh world directory")
    restore_parser.add_argument(
        "destination",
        type=Path,
        help="Fresh destination world directory; it must not already exist",
    )
    restore_parser.add_argument(
        "--snapshot",
        default="latest",
        help="Snapshot ID to restore (default: latest)",
    )
    restore_parser.add_argument(
        "--profile",
        choices=RESTORE_PROFILES,
        default=None,
        help="Restore compression profile (native engine default: fast)",
    )
    restore_parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Show object, BASE/DELTA, byte-count, and timing details",
    )
    for name in ("delete", "rollover"):
        mutation = subparsers.add_parser(
            name,
            help="Delete one snapshot" if name == "delete" else "Advance BASE to a retained snapshot",
        )
        mutation.add_argument("snapshot", help="Exact committed snapshot ID")
        mutation.add_argument(
            "--yes",
            action="store_true",
            help="Confirm without an interactive prompt (required for automation)",
        )
    return parser


def _default_repository() -> Path:
    """Discover the active repository from the server's EndKeep configuration."""
    server_root = Path.cwd()
    config_path = server_root / "plugins" / "endkeep" / "config.toml"
    if tomllib is not None and config_path.is_file():
        with config_path.open("rb") as stream:
            config = tomllib.load(stream)
        storage = config.get("storage", {})
        configured = storage.get("path") if isinstance(storage, dict) else None
        if not isinstance(configured, str) or not configured.strip():
            raise ValueError(f"invalid storage.path in {config_path}")
        storage_root = Path(configured)
        if not storage_root.is_absolute():
            storage_root = server_root / storage_root
        return storage_root / "repo"
    return server_root / "backups" / "repo"


def _restore_row(repo, row, destination, binary, profile=None, verbose=False, interactive=False):
    if row["type"] == "raw":
        with RepositoryLock(repo):
            restore_raw(repo.parent / "raw" / row["snapshot"], destination)
    else:
        command_restore(
            repo,
            destination,
            row["snapshot"],
            native_binary=binary,
            profile=profile,
            verbose=verbose,
            show_progress=not interactive,
        )
    if interactive or row["type"] == "raw":
        print(f"World restored to {destination}")
    return 0


def _interactive(repo, binary):
    print("EndKeep Recovery")
    while True:
        if not (repo / "HEAD").exists() and not (repo.parent / "raw").exists():
            choice = "o"
            print("No backups found.")
        else:
            _, rows = _rows(repo)
            print(f"\n{repo.parent} · {len(rows)} backups")
            for row in rows[:-6:-1]:
                print(_display(row))
            print("[L] List all   [V] Verify compressed backups   [O] Open folder   [Q] Quit")
            choice = input("Backup ID [latest]: ").strip().lower() or "latest"
        if choice == "q":
            return 0
        if choice == "o":
            value = input("Backup folder (Enter to exit): ").strip().strip('"')
            if not value:
                return 0
            folder = Path(value).expanduser().resolve()
            repo = folder if (folder / "HEAD").is_file() else folder / "repo"
            continue
        if choice == "v":
            if (repo / "HEAD").is_file():
                command_verify(repo, native_binary=binary, show_progress=True)
            else:
                print("No compressed backups yet.")
            continue
        if choice == "l":
            command_list(repo, as_json=False)
            choice = input("Backup ID [latest]: ").strip().lower() or "latest"
            if choice == "q":
                return 0
        try:
            row = Catalog.resolve(rows, choice)
        except ValueError as exc:
            print(exc)
            continue
        print("Restore", _display(row))
        default = Path.cwd() / f"restored-{row['number']}"
        while True:
            dest = Path(input(f"Destination [{default}]: ").strip().strip('"') or default).expanduser().resolve()
            if not dest.exists():
                break
            print(f"Directory already exists: {dest}")
        print("Restoring world...")
        return _restore_row(repo, row, dest, binary, interactive=True)


def main(argv: Sequence[str] | None = None, *, standalone_dir: Path | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    repo = (args.repo if args.repo is not None else _default_repository()).resolve()
    native_binary = None
    if args.command != "list":
        native_binary = discover_native_binary(args.native_binary, adjacent=standalone_dir)

    if args.command is None:
        if not sys.stdin.isatty():
            parser.error("Specify a command when not using a terminal.")
        if args.repo is None and standalone_dir is not None and not repo.exists():
            for base in (Path.cwd(), standalone_dir, standalone_dir.parent):
                candidates = (base / "backups" / "repo", base / "repo")
                found = next((p for p in candidates if (p / "HEAD").is_file() or (p.parent / "raw").is_dir()), None)
                if found:
                    repo = found
                    break
        return _interactive(repo, native_binary)
    if args.command in ("delete", "rollover"):
        return command_mutation(repo, args.command, args.snapshot, yes=args.yes, native_binary=native_binary)
    if args.command == "list":
        return command_list(repo, as_json=args.json)
    if args.command == "verify":
        return command_verify(
            repo,
            verbose=args.verbose,
            show_progress=True,
            native_binary=native_binary,
        )
    if args.command == "restore":
        row = Catalog.resolve(_rows(repo)[1], args.snapshot)
        return _restore_row(repo, row, args.destination.resolve(), native_binary, args.profile, args.verbose)
    parser.error(f"unknown command: {args.command}")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
