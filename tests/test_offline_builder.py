from __future__ import annotations

import json
import subprocess
import sys
import tomllib
from importlib.metadata import distribution
from pathlib import Path

import pytest

from endstone_endkeep.offline.cli import _default_repository, _new_progress_bar, _progress_write, build_parser


def test_generated_offline_script_is_self_contained(tmp_path: Path) -> None:
    output = tmp_path / "endkeep-offline.py"
    subprocess.run(
        [sys.executable, "tools/build_offline.py", "--output", str(output)],
        check=True,
    )
    generated = output.read_text(encoding="utf-8")
    assert "from endstone_endkeep" not in generated
    assert "import endstone_endkeep" not in generated
    assert "_endkeep_standalone" in generated

    completed = subprocess.run(
        [sys.executable, "-IS", str(output), "--help"],
        check=False,
        text=True,
        capture_output=True,
    )
    assert completed.returncode == 0, completed.stderr
    assert "Offline EndKeep repository" in completed.stdout


def test_core_import_does_not_load_endstone_runtime() -> None:
    completed = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import sys; "
                "import endstone_endkeep.logical.format; "
                "loaded = sorted(name for name in sys.modules if name.startswith('endstone')); "
                "assert 'endstone' not in sys.modules, loaded"
            ),
        ],
        check=False,
        text=True,
        capture_output=True,
    )
    assert completed.returncode == 0, completed.stderr


def test_wheel_exposes_endkeep_console_script() -> None:
    entry_points = distribution("endstone-endkeep").entry_points
    assert any(entry.name == "endkeep" and entry.value == "endstone_endkeep.offline.cli:main" for entry in entry_points)


def test_cli_discovers_configured_repository(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    assert _default_repository() == tmp_path / "backups" / "repo"
    plugin_config = tmp_path / "plugins" / "endkeep" / "config.toml"
    plugin_config.parent.mkdir(parents=True)
    plugin_config.write_text('[storage]\npath = "custom-backups"\n', encoding="utf-8")
    assert tomllib.loads(plugin_config.read_text(encoding="utf-8"))["storage"]["path"] == "custom-backups"
    assert _default_repository() == tmp_path / "custom-backups" / "repo"
    plugin_config.write_text(f"[storage]\npath = {json.dumps(str(tmp_path / 'absolute'))}\n", encoding="utf-8")
    assert _default_repository() == tmp_path / "absolute" / "repo"
    assert build_parser().parse_args(["--repo", "manual/repo", "list"]).repo == Path("manual/repo")


def test_progress_without_site_packages(capsys):
    bar = _new_progress_bar(total=2, desc="Verify", unit="objects")
    bar.update(2)
    bar.close()
    _progress_write("details")
    err = capsys.readouterr().err
    assert "100%" in err and "details" in err


def test_recovery_files_follow_storage_and_refresh(tmp_path, monkeypatch):
    from endstone_endkeep.offline import install

    package = tmp_path / "plugin"
    monkeypatch.setattr(install, "_PACKAGE", package)
    storage = tmp_path / "custom backups"
    storage.mkdir()
    script = b'"""Standalone EndKeep offline repository management tool."""'
    files = {
        "offline/recovery.txt": script,
        "bin/endkeep-replay": b"linux",
        "bin/endkeep-replay.exe": b"windows",
        "bin/endkeep-switch.dll": b"plugin only",
        "native-licenses/zstd.txt": b"license",
    }
    for name, data in files.items():
        path = package / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    install.install_recovery(storage)
    target = storage / "endkeep.py"
    assert target.read_bytes() == script
    assert (storage / "endkeep-licenses/zstd.txt").read_bytes() == b"license"
    assert not (storage / "bin/endkeep-switch.dll").exists()
    target.touch()
    stamp = target.stat().st_mtime_ns
    (storage / "bin/endkeep-replay.exe").unlink()
    (package / "bin/endkeep-replay").write_bytes(b"newer")
    install.install_recovery(storage)
    assert target.stat().st_mtime_ns == stamp
    assert (storage / "bin/endkeep-replay.exe").read_bytes() == b"windows"
    assert (storage / "bin/endkeep-replay").read_bytes() == b"newer"
    target.write_bytes(b"unrelated")
    with pytest.raises(FileExistsError):
        install.install_recovery(storage)
    assert target.read_bytes() == b"unrelated"


def test_standalone_repo_is_relative_to_script_unless_explicit(tmp_path, monkeypatch):
    from endstone_endkeep.offline import cli

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cli, "command_list", lambda repo, **kwargs: repo)
    storage = tmp_path / "copy"
    assert cli.main(["list"], standalone_dir=storage) == storage / "repo"
    assert cli.main(["--repo", "another", "list"], standalone_dir=storage) == tmp_path / "another"
