"""Choose a bounded fan-in from the available memory and actual Zstd windows."""

from __future__ import annotations

import os
import sys
from pathlib import Path

try:
    import zstandard as zstd
except ModuleNotFoundError:
    zstd = None

_MIB = 1024**2


def available_memory() -> int | None:
    if sys.platform == "win32":
        return _windows_available_memory()
    if sys.platform != "linux":
        return None
    try:
        info = Path("/proc/meminfo").read_text()
        available = int(next(line for line in info.splitlines() if line.startswith("MemAvailable:")).split()[1]) * 1024
        membership = next(
            (line[3:] for line in Path("/proc/self/cgroup").read_text().splitlines() if line.startswith("0::")),
            None,
        )
        if membership is None:
            return available
        root = Path("/sys/fs/cgroup")
        group = root / membership.lstrip("/")
        while group.is_relative_to(root):
            maximum, current = group / "memory.max", group / "memory.current"
            if maximum.exists() and current.exists():
                limit = maximum.read_text().strip()
                if limit != "max":
                    # The clone operation itself can fill a constrained cgroup with
                    # reclaimable file pages. Count inactive file cache conservatively.
                    reclaimable = 0
                    try:
                        for line in (group / "memory.stat").read_text().splitlines():
                            name, value = line.split()
                            if name == "inactive_file":
                                reclaimable = int(value)
                                break
                    except (OSError, ValueError):
                        pass
                    capacity = int(limit)
                    headroom = max(0, capacity - int(current.read_text()) + reclaimable)
                    available = min(available, capacity, headroom)
            if group == root:
                break
            group = group.parent
        return available
    except (OSError, ValueError, StopIteration):
        return None


def _windows_available_memory() -> int | None:
    """Physical memory and commit headroom, without an extra dependency."""
    import ctypes
    from ctypes import wintypes

    class MemoryStatus(ctypes.Structure):
        _fields_ = [
            ("length", wintypes.DWORD),
            ("load", wintypes.DWORD),
            ("total_phys", ctypes.c_uint64),
            ("avail_phys", ctypes.c_uint64),
            ("total_page_file", ctypes.c_uint64),
            ("avail_page_file", ctypes.c_uint64),
            ("total_virtual", ctypes.c_uint64),
            ("avail_virtual", ctypes.c_uint64),
            ("avail_extended_virtual", ctypes.c_uint64),
        ]

    status = MemoryStatus()
    status.length = ctypes.sizeof(status)
    try:
        query = ctypes.WinDLL("kernel32", use_last_error=True).GlobalMemoryStatusEx
        query.argtypes = [ctypes.POINTER(MemoryStatus)]
        query.restype = wintypes.BOOL
        if query(ctypes.byref(status)):
            return min(status.avail_phys, status.avail_page_file)
    except OSError:
        pass
    return None


def choose_fanin(paths: list[Path], available: int | None) -> int:
    """Reserve most headroom for database, compressor, parent and variable KV sizes."""
    if not paths:
        return 2
    if zstd is None:
        limit = 2
    elif available is None:
        limit = 8
    else:
        largest = _MIB
        for path in paths:
            with path.open("rb") as source:
                window = zstd.get_frame_parameters(source.read(18)).window_size
            largest = max(largest, window + _MIB)
        # Measured native streams with a 2 MiB window consume about 3 MiB each.
        # This is a conservative planning heuristic, not a hard allocator limit.
        limit = max(2, available // (4 * largest))
    if os.name == "posix":
        import resource

        soft, _ = resource.getrlimit(resource.RLIMIT_NOFILE)
        if soft != resource.RLIM_INFINITY:
            limit = min(limit, max(2, soft - 32))
    # Bound the command-line length as well as the number of open streams.
    return max(2, min(limit, len(paths), 128))


def choose_compression_threads(level: int, requested: int, available: int | None) -> int:
    """Treat the configured worker count as a ceiling, not a minimum.

    Zstd's single-thread context estimate excludes its streaming job buffers.
    Reserve 64 MiB for the caller and other pipeline state, then budget
    conservatively for a context and multiple windows per worker.
    """
    if requested <= 0 or zstd is None:
        return 0
    if available is None:
        return min(requested, 1)
    params = zstd.ZstdCompressionParameters.from_level(level, threads=0)
    per_worker = params.estimated_compression_context_size() + 8 * (1 << params.window_log) + 4 * _MIB
    return min(requested, max(0, (available - 64 * _MIB) // per_worker))
