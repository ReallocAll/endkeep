from __future__ import annotations

import argparse
import pprint
import sysconfig
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

MODULES = (
    "bds/model.py",
    "repository/catalog.py",
    "staging/metadata.py",
    "logical/format.py",
    "logical/diff.py",
    "logical/merge.py",
    "logical/sidecar.py",
    "logical/amulet_reader.py",
    "repository/objects.py",
    "repository/native.py",
    "repository/native_budget.py",
    "repository/priority.py",
    "repository/latest_cache.py",
    "repository/progress.py",
    "repository/manifest.py",
    "repository/reader.py",
    "repository/transaction.py",
    "repository/rollover.py",
    "repository/mutation.py",
    "repository/gc.py",
    "repository/verify.py",
    "repository/lock.py",
    "offline/cli.py",
)

PACKAGES = ("", "bds", "staging", "logical", "repository", "offline")
SOURCE_NAMESPACE = "endstone_endkeep"
STANDALONE_NAMESPACE = "_endkeep_standalone"


def build(output: Path) -> None:
    root = Path(__file__).resolve().parents[1]
    package_root = root / "src" / SOURCE_NAMESPACE

    sources: dict[str, str] = {}
    for package in PACKAGES:
        relative = f"{package}/__init__.py" if package else "__init__.py"
        sources[relative] = ""

    for relative in MODULES:
        source = (package_root / relative).read_text(encoding="utf-8")
        sources[relative] = source.replace(SOURCE_NAMESPACE, STANDALONE_NAMESPACE)

    embedded = pprint.pformat(sources, width=120, sort_dicts=True)
    script = f'''#!/usr/bin/env python3
"""Standalone EndKeep offline repository management tool.

Generated from the EndKeep source tree. It does not require the EndKeep plugin
wheel or Endstone to be installed.
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

_SOURCES = {embedded}


def _run() -> int:
    with tempfile.TemporaryDirectory(prefix="endkeep-offline-") as temporary:
        root = Path(temporary) / "{STANDALONE_NAMESPACE}"
        for relative, source in _SOURCES.items():
            target = root / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(source, encoding="utf-8")

        sys.path.insert(0, temporary)
        try:
            from {STANDALONE_NAMESPACE}.offline.cli import main

            return main(standalone_dir=Path(__file__).resolve().parent)
        finally:
            sys.path.remove(temporary)


if __name__ == "__main__":
    try:
        raise SystemExit(_run())
    except (KeyboardInterrupt, EOFError):
        raise SystemExit("Cancelled.")
    except Exception as exc:
        raise SystemExit(str(exc)) from None
'''
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(script.encode("utf-8"))
    output.chmod(0o755)


def bundle_offline(script: Path, native_bundle: Path) -> Path:
    platform = sysconfig.get_platform().replace("-", "_").replace(".", "_")
    name = "endkeep-replay.exe" if platform.startswith("win_") else "endkeep-replay"
    binary = native_bundle / "bin" / name
    licenses = sorted((native_bundle / "licenses").glob("*.txt"))
    if not binary.is_file() or len(licenses) != 7:
        raise ValueError("incomplete native bundle")
    archive = script.parent / f"endkeep-offline-{platform}.zip"

    with ZipFile(archive, "w", compression=ZIP_DEFLATED, compresslevel=6) as output:
        output.write(script, "endkeep.py")
        output.write(binary, f"bin/{name}")
        for notice in licenses:
            output.write(notice, f"licenses/{platform}/{notice.name}")
    return archive


def combine(folder: Path):
    parts = sorted(folder.glob("endkeep-offline-*.zip"))
    if len(parts) != 2:
        raise ValueError("Expected Linux and Windows archives")
    combined = folder / "endkeep-offline.zip"
    script = None
    with ZipFile(combined, "w", compression=ZIP_DEFLATED) as out:
        for part in parts:
            with ZipFile(part) as z:
                payload = z.read("endkeep.py")
                if script is None:
                    script = payload
                    out.writestr("endkeep.py", payload)
                elif payload != script:
                    raise ValueError("Offline scripts differ")
                for info in z.infolist():
                    if info.filename != "endkeep.py":
                        out.writestr(info, z.read(info))
        if not {"bin/endkeep-replay", "bin/endkeep-replay.exe"} <= set(out.namelist()):
            raise ValueError("Missing engine")
    return combined


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=Path("dist/endkeep-offline.py"))
    parser.add_argument("--native-bundle", type=Path)
    parser.add_argument("--combine", type=Path)
    args = parser.parse_args()
    if args.combine:
        print(combine(args.combine))
        return 0
    build(args.output)
    print(args.output)
    if args.native_bundle:
        print(bundle_offline(args.output, args.native_bundle))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
