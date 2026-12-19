from __future__ import annotations

import os
import shutil
import stat
import sys
from collections.abc import Callable
from pathlib import Path

from endstone_endkeep.repository.progress import JobCancelled

_FICLONE = 0x40049409
_COPY_WRITEBACK_BYTES = 8 * 1024**2


class CloneError(RuntimeError):
    pass


def _copy_reflink_or_bytes(source: Path, destination: Path, cancel_check: Callable[[], None] | None = None) -> None:
    source_fd = os.open(source, os.O_RDONLY | getattr(os, "O_BINARY", 0))
    try:
        destination_fd = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
    except BaseException:
        os.close(source_fd)
        raise
    try:
        cloned = False
        if os.name == "posix":
            try:
                import fcntl

                fcntl.ioctl(destination_fd, _FICLONE, source_fd)
                cloned = True
            except OSError:
                cloned = False

        if not cloned:
            # The disposable clone needs no crash durability, but Linux's dirty
            # file cache is charged to the worker cgroup. Bound writeback and
            # release already-copied pages before a low memory limit is hit.
            bounded_writeback = sys.platform == "linux"
            offset = synced = 0

            def drain() -> None:
                nonlocal synced
                if not bounded_writeback or offset == synced:
                    return
                os.fdatasync(destination_fd)
                for fd in (source_fd, destination_fd):
                    try:
                        os.posix_fadvise(fd, synced, offset - synced, os.POSIX_FADV_DONTNEED)
                    except OSError:
                        # Cache advice is optional; writeback is not.
                        pass
                synced = offset

            while True:
                if cancel_check is not None:
                    cancel_check()
                chunk = os.read(source_fd, 1024 * 1024)
                if not chunk:
                    break
                view = memoryview(chunk)
                while view:
                    written = os.write(destination_fd, view)
                    if written <= 0:
                        raise OSError("short write while cloning raw snapshot")
                    view = view[written:]
                offset += len(chunk)
                if offset - synced >= _COPY_WRITEBACK_BYTES:
                    drain()
            drain()
    finally:
        os.close(destination_fd)
        os.close(source_fd)


def clone_world(
    raw_snapshot_root: Path,
    world_name: str,
    work_root: Path,
    snapshot_id: str,
    *,
    link_tables: bool = False,
    cancel_check: Callable[[], None] | None = None,
) -> Path:
    source = raw_snapshot_root / world_name
    if not source.is_dir():
        raise CloneError(f"raw world directory is missing: {source}")

    job_root = work_root / snapshot_id
    destination = job_root / world_name
    if job_root.exists():
        raise CloneError(f"processing clone already exists: {job_root}")
    destination.mkdir(parents=True)

    try:
        for current, dirnames, filenames in os.walk(source, followlinks=False):
            if cancel_check is not None:
                cancel_check()
            current_path = Path(current)
            relative = current_path.relative_to(source)
            destination_dir = destination / relative
            destination_dir.mkdir(parents=True, exist_ok=True)

            for dirname in dirnames:
                child = current_path / dirname
                info = child.lstat()
                if stat.S_ISLNK(info.st_mode) or (os.name == "nt" and child.is_junction()):
                    raise CloneError(f"raw snapshot contains directory symlink: {child}")

            for filename in filenames:
                if cancel_check is not None:
                    cancel_check()
                source_file = current_path / filename
                info = source_file.lstat()
                if not stat.S_ISREG(info.st_mode):
                    raise CloneError(f"raw snapshot contains non-regular file: {source_file}")
                target = destination_dir / filename
                if (
                    link_tables
                    and current_path == source / "db"
                    and source_file.suffix in {".ldb", ".sst"}
                    and source_file.stem.isascii()
                    and source_file.stem.isdecimal()
                ):
                    try:
                        os.link(source_file, target)
                        continue
                    except OSError:
                        pass
                _copy_reflink_or_bytes(source_file, target, cancel_check)
        return destination
    except JobCancelled:
        raise
    except Exception:
        shutil.rmtree(job_root, ignore_errors=True)
        raise


def remove_processing_clone(work_root: Path, snapshot_id: str) -> None:
    shutil.rmtree(work_root / snapshot_id, ignore_errors=True)
