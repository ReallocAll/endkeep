"""Include the prebuilt native executable in a platform-specific wheel."""

from __future__ import annotations

import os
import runpy
import sysconfig
from pathlib import Path

from hatchling.builders.hooks.plugin.interface import BuildHookInterface


class CustomBuildHook(BuildHookInterface):
    def initialize(self, version: str, build_data: dict) -> None:
        if version == "editable":
            return
        bundle_path = os.environ.get("ENDKEEP_NATIVE_BUNDLE")
        if not bundle_path:
            raise RuntimeError("Set ENDKEEP_NATIVE_BUNDLE to the installed native engine bundle")
        bundle = Path(bundle_path).resolve(strict=True)
        name = "endkeep-replay.exe" if os.name == "nt" else "endkeep-replay"
        binary = bundle / "bin" / name
        if not binary.is_file():
            raise FileNotFoundError(binary)
        if os.name != "nt" and not os.access(binary, os.X_OK):
            raise RuntimeError(f"native executable is not executable: {binary}")
        licenses = sorted((bundle / "licenses").glob("*.txt"))
        required = {"leveldb", "crc32c", "snappy", "zstd", "libdeflate", "isa-l", "openssl"}
        if {path.stem for path in licenses} != required:
            raise RuntimeError("native engine bundle must contain all seven dependency license notices")
        include = build_data["force_include"]
        include[str(binary)] = f"endstone_endkeep/bin/{name}"
        script = Path(self.root) / "build" / "endkeep.py"
        runpy.run_path(str(Path(self.root) / "tools/build_offline.py"))["build"](script)
        include[str(script)] = "endstone_endkeep/offline/recovery.txt"
        other = binary.with_name("endkeep-replay" if os.name == "nt" else "endkeep-replay.exe")
        if other.is_file():
            include[str(other)] = f"endstone_endkeep/bin/{other.name}"
            notices = sorted((bundle / "other-licenses").glob("*.txt"))
            if {path.stem for path in notices} != required:
                raise RuntimeError("missing cross-platform recovery license notices")
            for notice in notices:
                include[str(notice)] = f"endstone_endkeep/native-licenses/other-{notice.name}"
        switch = binary.with_name("endkeep-switch.dll" if os.name == "nt" else "endkeep-switch.so")
        if not switch.is_file():
            raise FileNotFoundError(switch)
        include[str(switch)] = f"endstone_endkeep/bin/{switch.name}"
        for license_file in licenses:
            include[str(license_file)] = f"endstone_endkeep/native-licenses/{license_file.name}"
        platform = sysconfig.get_platform().replace("-", "_").replace(".", "_")
        build_data["tag"] = f"py3-none-{platform}"
        build_data["pure_python"] = False
