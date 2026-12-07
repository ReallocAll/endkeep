"""Native codec and replay contract tests using Python-produced fixtures."""

from __future__ import annotations

import io
import json
import os
import subprocess
from pathlib import Path
from random import Random

import pytest
import zstandard as zstd

from endstone_endkeep.logical.diff import DiffStats, semantic_diff
from endstone_endkeep.logical.format import BASE_MAGIC, DELTA_MAGIC, DeltaOperation, write_base, write_delta
from endstone_endkeep.logical.merge import hash_state


@pytest.fixture
def native_binary() -> Path:
    path = os.environ.get("ENDKEEP_NATIVE_REPLAY")
    if not path:
        pytest.skip("set ENDKEEP_NATIVE_REPLAY to the native engine executable")
    return Path(path).resolve(strict=True)


def compressed(path: Path, data: bytes) -> Path:
    path.write_bytes(zstd.ZstdCompressor(level=1).compress(data))
    return path


def base(path: Path, state: list[tuple[bytes, bytes]]) -> Path:
    stream = io.BytesIO()
    write_base(stream, state)
    return compressed(path, stream.getvalue())


def delta(path: Path, operations: list[DeltaOperation]) -> Path:
    stream = io.BytesIO()
    write_delta(stream, operations)
    return compressed(path, stream.getvalue())


def run(binary: Path, *args: Path | str, valid: bool = True) -> dict:
    result = subprocess.run([str(binary), *map(str, args)], capture_output=True, text=True, check=False)
    if not valid:
        assert result.returncode != 0
        return {}
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def check_state(result: dict, state: list[tuple[bytes, bytes]]) -> None:
    expected = hash_state(state)
    assert (result["records"], result["value_bytes"], result["sha256"]) == (
        expected.records,
        expected.value_bytes,
        expected.sha256,
    )


def test_native_replay_random_and_grouped(native_binary, tmp_path):
    rng = Random(0xE0DCEE)
    keys = [b"", b"a", b"a\x00", b"a\x01", b"\x80", b"\xff", b"\xff\x00"] + [n.to_bytes(2, "big") for n in range(30)]
    keys.sort()
    for case in range(30):
        states = [
            [(key, rng.choice([b"", b"v", rng.randbytes(12), b"x" * 140000])) for key in keys if rng.random() < 0.6]
            for _ in range(7)
        ]
        path = base(tmp_path / f"base-{case}", states[0])
        deltas = [
            delta(tmp_path / f"delta-{case}-{i}", list(semantic_diff(a, b, DiffStats())))
            for i, (a, b) in enumerate(zip(states, states[1:], strict=False))
        ]
        check_state(run(native_binary, path, *deltas), states[-1])
        runs = [tmp_path / f"run-{case}-{i}" for i in range(3)]
        for i, summary in enumerate(runs):
            run(native_binary, "--summarize", summary, *deltas[2 * i : 2 * i + 2])
        combined = tmp_path / f"combined-{case}"
        run(native_binary, "--summarize", combined, *runs[:2])
        check_state(run(native_binary, path, combined, runs[2]), states[-1])


def test_native_replay_preserves_delete_precondition(native_binary, tmp_path):
    empty = base(tmp_path / "empty", [])
    populated = base(tmp_path / "populated", [(b"a", b"")])
    delete = delta(tmp_path / "delete", [DeltaOperation.delete(b"a")])
    put = delta(tmp_path / "put", [DeltaOperation.put(b"a", b"")])
    summary = tmp_path / "summary"
    run(native_binary, "--summarize", summary, delete, put)
    run(native_binary, empty, summary, valid=False)
    check_state(run(native_binary, populated, summary), [(b"a", b"")])
    run(native_binary, "--summarize", tmp_path / "bad-summary", delete, delete, valid=False)
    other = tmp_path / "other"
    run(native_binary, "--summarize", other, put, delete)
    check_state(run(native_binary, empty, other), [])
    run(native_binary, empty, other, summary, valid=False)


@pytest.mark.parametrize(
    "payload",
    [
        b"bad magic",
        BASE_MAGIC + b"\x80\x00",  # noncanonical length
        BASE_MAGIC + b"\x01a\x05v",  # truncated field
        BASE_MAGIC + b"\x01a\x00\x01a\x00",  # duplicate key
        BASE_MAGIC + b"\xff" * 9 + b"\x02",  # overflow
    ],
)
def test_native_replay_malformed_base(native_binary, tmp_path, payload):
    run(native_binary, compressed(tmp_path / "bad", payload), valid=False)


def test_native_replay_malformed_delta_and_zstd(native_binary, tmp_path):
    path = base(tmp_path / "base", [(b"a", b"v")])
    bad = compressed(tmp_path / "bad", DELTA_MAGIC + b"\x02\x01a")
    run(native_binary, path, bad, valid=False)
    truncated = tmp_path / "truncated"
    truncated.write_bytes(path.read_bytes()[:-1])
    run(native_binary, truncated, valid=False)
    trailing = tmp_path / "trailing"
    trailing.write_bytes(path.read_bytes() + b"invalid trailing data")
    run(native_binary, trailing, valid=False)
    concatenated = tmp_path / "concatenated"
    concatenated.write_bytes(zstd.ZstdCompressor().compress(BASE_MAGIC) + zstd.ZstdCompressor().compress(b"\x01a\x01v"))
    check_state(run(native_binary, concatenated), [(b"a", b"v")])
