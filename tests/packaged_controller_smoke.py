"""Exercise the installed wheel in a clean environment with no Amulet bindings."""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import shutil
import subprocess
import time
from pathlib import Path

from endstone_endkeep.logical.merge import hash_state
from endstone_endkeep.offline.cli import command_verify
from endstone_endkeep.repository.controller import RepositoryController
from endstone_endkeep.repository.manifest import ManifestStore
from endstone_endkeep.repository.native import discover_native_binary


def outcome(client: RepositoryController) -> dict:
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        item = client.poll_result()
        if item is not None:
            return item
        time.sleep(0.05)
    raise RuntimeError("packaged controller job timed out")


def smoke(storage: Path) -> None:
    assert importlib.util.find_spec("amulet") is None
    assert not os.environ.get("ENDKEEP_NATIVE_BINARY")
    binary = discover_native_binary()
    assert binary is not None and binary.is_file()
    expected = hash_state([(b"b", b"changed"), (b"c", b"3")])
    client = RepositoryController(
        storage,
        priority="background",
        native_binary=binary,
        compression_level=6,
        compression_threads=4,
        max_pending=18,
        max_age_days=3,
        min_free_space_gib=0,
        keep_days=7,
        keep_last=28,
        verify_mode="normal",
    )
    try:
        assert outcome(client)["kind"] == "startup"
        assert client.recovery_error is None, client.recovery_error
        assert (storage / "endkeep.py").is_file()
        assert (storage / "bin" / binary.name).is_file()
        assert client.start_maintenance("LOGIC_ONLY")
        result = outcome(client)
        assert not result["maintenance"]["failures"], result
        assert len(result["maintenance"]["committed"]) == 2, result
        manifest = ManifestStore(storage / "repo").load_current()
        assert manifest is not None
        assert [node.type for node in manifest.chain] == ["base", "delta"]
        assert manifest.chain[-1].state_sha256 == expected.sha256
        assert (storage / "latest-state" / "db").is_dir()
        assert not list((storage / "raw").iterdir())
        for profile in ("fast", "balanced", "compact"):
            assert client.start_export("20261006-163000", profile)
            result = outcome(client)
            assert result["kind"] == "export", result
            destination = Path(result["export"]["destination"]).resolve()
            assert destination == storage / "exports" / "20261006-163000"
            scan = json.loads(subprocess.check_output([str(binary), "--scan", str(destination / "db")], text=True))
            assert (scan["records"], scan["value_bytes"], scan["sha256"]) == (
                expected.records,
                expected.value_bytes,
                expected.sha256,
            )
            # The public export path deliberately refuses to overwrite an existing export.
            shutil.rmtree(destination)
    finally:
        client.close()
    assert not (storage / "worker-runtime.json").exists()
    assert command_verify(storage / "repo", native_binary=binary) == 0
    print("PASS installed controller BASE, DELTA, all restore profiles and verify without Amulet")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("storage", type=Path)
    smoke(parser.parse_args().storage.resolve())
