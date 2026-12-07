from __future__ import annotations

import hashlib
import heapq
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass

from .format import DeltaOperation, encode_uvarint


class MergeError(ValueError):
    """Raised when a DELTA cannot be validly applied to its parent state."""


_SENTINEL = object()


def apply_delta(
    state: Iterable[tuple[bytes, bytes]],
    delta: Iterable[DeltaOperation],
    *,
    cancel_check: Callable[[], None] | None = None,
) -> Iterator[tuple[bytes, bytes]]:
    state_it = iter(state)
    delta_it = iter(delta)
    state_item = next(state_it, _SENTINEL)
    operation = next(delta_it, _SENTINEL)
    consumed = 0

    while state_item is not _SENTINEL or operation is not _SENTINEL:
        if cancel_check is not None:
            consumed += 1
            if consumed % 16384 == 0:
                cancel_check()
        if operation is _SENTINEL:
            yield state_item
            state_item = next(state_it, _SENTINEL)
            continue
        if state_item is _SENTINEL:
            if operation.kind == "delete":
                raise MergeError(f"DELTA deletes absent key {operation.key!r}")
            assert operation.value is not None
            yield operation.key, operation.value
            operation = next(delta_it, _SENTINEL)
            continue

        state_key, state_value = state_item
        if state_key < operation.key:
            yield state_key, state_value
            state_item = next(state_it, _SENTINEL)
        elif operation.key < state_key:
            if operation.kind == "delete":
                raise MergeError(f"DELTA deletes absent key {operation.key!r}")
            assert operation.value is not None
            yield operation.key, operation.value
            operation = next(delta_it, _SENTINEL)
        else:
            if operation.kind == "put":
                assert operation.value is not None
                yield operation.key, operation.value
            state_item = next(state_it, _SENTINEL)
            operation = next(delta_it, _SENTINEL)


def apply_deltas(
    state: Iterable[tuple[bytes, bytes]],
    deltas: Iterable[Iterable[DeltaOperation]],
    *,
    cancel_check: Callable[[], None] | None = None,
) -> Iterator[tuple[bytes, bytes]]:
    """Merge sorted DELTAs by key and chronological order in one BASE pass."""
    streams = [iter(delta) for delta in deltas]
    heap: list[tuple[bytes, int, DeltaOperation]] = []
    consumed = 0

    def checkpoint() -> None:
        nonlocal consumed
        consumed += 1
        if cancel_check is not None and consumed % 16384 == 0:
            cancel_check()

    def advance(index: int) -> None:
        op = next(streams[index], None)
        if op is not None:
            heapq.heappush(heap, (op.key, index, op))

    for index in range(len(streams)):
        checkpoint()
        advance(index)

    def resolve(key: bytes, value: bytes | None) -> bytes | None:
        while heap and heap[0][0] == key:
            checkpoint()
            _, index, op = heapq.heappop(heap)
            if op.kind == "delete":
                if value is None:
                    raise MergeError(f"DELTA deletes absent key {key!r}")
                value = None
            else:
                assert op.value is not None
                value = op.value
            advance(index)
        return value

    for key, value in state:
        checkpoint()
        while heap and heap[0][0] < key:
            pending_key = heap[0][0]
            pending_value = resolve(pending_key, None)
            if pending_value is not None:
                yield pending_key, pending_value
        if heap and heap[0][0] == key:
            result = resolve(key, value)
            if result is not None:
                yield key, result
        else:
            yield key, value

    while heap:
        key = heap[0][0]
        result = resolve(key, None)
        if result is not None:
            yield key, result


@dataclass(frozen=True)
class StateStats:
    records: int
    value_bytes: int
    sha256: str


def hash_state(
    state: Iterable[tuple[bytes, bytes]],
    *,
    progress: Callable[[int], None] | None = None,
    progress_interval: int = 16384,
) -> StateStats:
    if progress_interval <= 0:
        raise ValueError("progress_interval must be positive")

    hasher = hashlib.sha256()
    records = 0
    value_bytes = 0
    pending_progress = 0
    previous: bytes | None = None
    for key, value in state:
        if previous is not None and key <= previous:
            raise MergeError("state is not strictly increasing")
        hasher.update(encode_uvarint(len(key)))
        hasher.update(key)
        hasher.update(encode_uvarint(len(value)))
        hasher.update(value)
        previous = key
        records += 1
        value_bytes += len(value)

        if progress is not None:
            pending_progress += 1
            if pending_progress >= progress_interval:
                progress(pending_progress)
                pending_progress = 0

    if progress is not None and pending_progress:
        progress(pending_progress)

    return StateStats(records, value_bytes, hasher.hexdigest())
