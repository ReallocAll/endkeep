"""Refresh the portable recovery files from the installed plugin wheel."""

from __future__ import annotations

import os
import shutil
from pathlib import Path
from tempfile import NamedTemporaryFile

_PACKAGE = Path(__file__).resolve().parents[1]


def _install(source: Path, target: Path) -> None:
    if target.parent.is_symlink() or target.parent.is_junction() or target.is_symlink():
        raise OSError(f"Refusing to update linked recovery path: {target}")
    target.parent.mkdir(exist_ok=True)
    if (
        target.is_file()
        and source.stat().st_size == target.stat().st_size
        and source.read_bytes() == target.read_bytes()
    ):
        return
    with NamedTemporaryFile(dir=target.parent, delete=False) as temporary:
        path = Path(temporary.name)
    try:
        shutil.copy(source, path)
        os.replace(path, target)
    finally:
        path.unlink(missing_ok=True)


def install_recovery(storage: Path) -> None:
    script = _PACKAGE / "offline" / "recovery.txt"
    if not script.is_file():  # Editable source checkouts have no generated payload.
        return
    target = storage / "endkeep.py"
    if target.is_file():
        with target.open("rb") as current:
            if b"Standalone EndKeep offline" not in current.read(128):
                raise FileExistsError(f"Unrecognized recovery script: {target}")
    for source in sorted((_PACKAGE / "native-licenses").glob("*.txt")):
        _install(source, storage / "endkeep-licenses" / source.name)
    for source in sorted((_PACKAGE / "bin").glob("endkeep-replay*")):
        _install(source, storage / "bin" / source.name)
    _install(script, target)
