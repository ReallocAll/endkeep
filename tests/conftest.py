import ctypes
import sys

if sys.platform == "linux":
    # Tests share a process; Amulet is a development-only reference implementation.
    # Load GCC's unwinder before Endstone's bundled LLVM libunwind.
    ctypes.CDLL("libgcc_s.so.1", mode=ctypes.RTLD_GLOBAL)
