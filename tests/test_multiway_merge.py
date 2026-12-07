from random import Random

import pytest

from endstone_endkeep.logical.diff import DiffStats, semantic_diff
from endstone_endkeep.logical.format import DeltaOperation
from endstone_endkeep.logical.merge import MergeError, apply_delta, apply_deltas


def test_multiway_matches_sequential_replay():
    rng = Random(20261207)
    for _ in range(100):
        states = [
            [(bytes([k]), rng.choice([b"", b"a", b"b"])) for k in range(50) if rng.random() < 0.6]
            for _ in range(rng.randrange(2, 20))
        ]
        deltas = [list(semantic_diff(a, b, DiffStats())) for a, b in zip(states, states[1:], strict=False)]
        sequential = states[0]
        for delta in deltas:
            sequential = list(apply_delta(sequential, delta))
        assert list(apply_deltas(states[0], deltas)) == sequential == states[-1]


def test_multiway_rejects_intermediate_invalid_delete():
    with pytest.raises(MergeError, match="deletes absent key"):
        list(apply_deltas([], [[DeltaOperation.delete(b"a")], [DeltaOperation.put(b"a", b"1")]]))


def test_multiway_empty_and_long_chain():
    assert list(apply_deltas([], [])) == []
    assert list(apply_deltas([(b"a", b"")], [[] for _ in range(2200)])) == [(b"a", b"")]


def test_multiway_cancellation_on_deleted_records():
    def cancel():
        raise RuntimeError("cancelled")

    base = [(i.to_bytes(4, "big"), b"") for i in range(20000)]
    delta = [DeltaOperation.delete(key) for key, _ in base]
    with pytest.raises(RuntimeError, match="cancelled"):
        list(apply_deltas(base, [delta], cancel_check=cancel))
