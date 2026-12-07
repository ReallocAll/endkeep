"""Background thread and child scheduling; never change the BDS process priority."""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import sys
import threading

_NICE = {"conservative": 15, "background": 8, "balanced": 3, "throughput": 0}
_local = threading.local()


def apply_priority(priority: str) -> None:
    _local.priority = priority
    if sys.platform == "linux":
        # Linux nice and ioprio are per-task. The engine inherits both when
        # spawned by this thread. Do not set the process leader's priority.
        try:
            tid = threading.get_native_id()
            os.setpriority(os.PRIO_PROCESS, tid, max(os.getpriority(os.PRIO_PROCESS, tid), _NICE[priority]))
            ionice = shutil.which("ionice")
            if ionice and priority != "throughput":
                args = (
                    ["-c", "3"]
                    if priority == "conservative"
                    else ["-c", "2", "-n", "7" if priority == "background" else "4"]
                )
                subprocess.run(
                    [ionice, *args, "-p", str(tid)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False
                )
        except OSError:
            logging.getLogger(__name__).warning("Could not apply repository thread priority", exc_info=True)
    elif os.name == "nt":
        import ctypes
        from ctypes import wintypes

        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.GetCurrentThread.restype = wintypes.HANDLE
        kernel.SetThreadPriority.argtypes = (wintypes.HANDLE, ctypes.c_int)
        kernel.SetThreadPriority.restype = wintypes.BOOL
        level = {"conservative": -2, "background": -1, "balanced": -1, "throughput": 0}[priority]
        if not kernel.SetThreadPriority(kernel.GetCurrentThread(), level):
            logging.getLogger(__name__).warning("Could not apply repository thread priority")


def native_process_options() -> dict:
    env = os.environ.copy()
    # Do not inherit a server-specific allocator or other preload hooks.
    env.pop("LD_PRELOAD", None)
    options = {"env": env}
    if os.name == "nt":
        priority = getattr(_local, "priority", "throughput")
        flags = {"conservative": 0x40, "background": 0x4000, "balanced": 0x4000, "throughput": 0}
        options["creationflags"] = flags[priority]
    return options
