from __future__ import annotations

from collections.abc import Callable
from contextlib import ExitStack
from dataclasses import replace
from typing import TYPE_CHECKING

from endstone_endkeep.logical.diff import DiffStats, compose_delta_pair
from endstone_endkeep.logical.format import iter_delta, write_delta
from endstone_endkeep.logical.merge import hash_state

from .catalog import Catalog
from .manifest import ManifestStore, RepositoryManifest
from .objects import ObjectStore
from .reader import RepositoryReader
from .rollover import Rollover
from .transaction import RepositoryTransaction

if TYPE_CHECKING:
    from .native import NativeLogicalizer


class SnapshotMutator:
    """Snapshot edits. The caller must serialize jobs and hold the repository lock."""

    def __init__(
        self,
        manifests: ManifestStore,
        objects: ObjectStore,
        *,
        fault_hook: Callable[[str], None] | None = None,
        cancel_check: Callable[[], None] | None = None,
        phase: Callable[[str], None] | None = None,
        native: NativeLogicalizer | None = None,
    ) -> None:
        self.manifests = manifests
        self.objects = objects
        self.reader = RepositoryReader(objects)
        self.fault_hook = fault_hook
        self.cancel_check = cancel_check
        self.phase = phase
        self.native = native

    def delete(self, manifest: RepositoryManifest, snapshot: str) -> RepositoryManifest:
        self._assert_current(manifest)
        index = self.reader._index_of(manifest, snapshot)
        if len(manifest.chain) == 1:
            raise ValueError("cannot delete the only recovery point")

        if index == 0:
            return self._rollover(manifest, 1)

        if index == len(manifest.chain) - 1:
            updated = RepositoryManifest(manifest.generation + 1, manifest.chain[:-1])
        else:
            successor = manifest.chain[index + 1]
            if self.native is not None:
                object_meta = self.native.bridge(manifest, index, cancel_check=self.cancel_check)
            else:
                previous = manifest.chain[index - 1]
                stats = DiffStats()

                # Walk the predecessor and two adjacent DELTAs together. A single
                # key-wise merge avoids replaying the old chain twice and never
                # buffers the full world state, including when most keys disappear.
                with ExitStack() as stack:
                    predecessor = self.reader.iter_state(
                        manifest, snapshot=previous.snapshot, cancel_check=self.cancel_check
                    )
                    stack.callback(predecessor.close)
                    removed_stream = stack.enter_context(self.objects.open_logical(manifest.chain[index].object))
                    successor_stream = stack.enter_context(self.objects.open_logical(successor.object))
                    object_meta, delta_stats = self.objects.create(
                        lambda stream: write_delta(
                            stream,
                            compose_delta_pair(
                                predecessor,
                                iter_delta(removed_stream),
                                iter_delta(successor_stream),
                                stats,
                                progress=(lambda _amount: self.cancel_check())
                                if self.cancel_check is not None
                                else None,
                            ),
                        ),
                        cancel_check=self.cancel_check,
                    )
                if delta_stats.records != stats.delta_records:
                    raise RuntimeError("bridge DELTA operation count does not match semantic diff stats")
                self._check_stats(
                    successor,
                    stats.state_sha256,
                    stats.current_records,
                    stats.current_value_bytes,
                )
                self.objects.verify(object_meta, cancel_check=self.cancel_check)

            bridge = replace(successor, object=object_meta)
            updated = RepositoryManifest(
                manifest.generation + 1,
                (*manifest.chain[:index], bridge, *manifest.chain[index + 2 :]),
            )

            # Replay the newly built chain, not the original successor delta.
            if self.native is not None:
                prefix = RepositoryManifest(updated.generation, updated.chain[: index + 1])
                replay = self.native.verify_state(prefix, cancel_check=self.cancel_check)
            else:
                replay = hash_state(
                    self.reader.iter_state(updated, snapshot=successor.snapshot, cancel_check=self.cancel_check),
                    progress=(lambda _amount: self.cancel_check()) if self.cancel_check is not None else None,
                )
            self._check_stats(successor, replay.sha256, replay.records, replay.value_bytes)

        if self.cancel_check is not None:
            self.cancel_check()
        if self.phase is not None:
            self.phase("commit")
        RepositoryTransaction(self.manifests, fault_hook=self.fault_hook).commit(updated)
        return updated

    def rollover(self, manifest: RepositoryManifest, snapshot: str) -> RepositoryManifest:
        self._assert_current(manifest)
        index = self.reader._index_of(manifest, snapshot)
        if index == 0:
            raise ValueError("selected snapshot is already the BASE; no older recovery points to discard")
        pins = Catalog(self.manifests.repo_root).pins
        remove = {n.snapshot for n in manifest.chain[:index]} - pins
        if not remove:
            raise ValueError("All older backups are pinned.")
        first = next(i for i, n in enumerate(manifest.chain) if n.snapshot not in remove)
        if first:
            manifest = self._rollover(manifest, first)
        return self.remove_gaps(manifest, remove)

    def remove_gaps(self, manifest, remove):
        # Each verified bridge is committed independently. A cancellation leaves
        # a valid chain and never removes a retained point.
        for node in manifest.chain:
            if node.snapshot in remove:
                manifest = self.delete(manifest, node.snapshot)
        return manifest

    def _rollover(self, manifest: RepositoryManifest, index: int) -> RepositoryManifest:
        updated, _result = Rollover(
            self.manifests,
            self.objects,
            fault_hook=self.fault_hook,
            native=self.native,
        ).run(manifest, index, cancel_check=self.cancel_check, phase=self.phase)
        # Rollover verifies the streamed BASE identity before publication.
        return updated

    def _assert_current(self, manifest: RepositoryManifest) -> None:
        if self.manifests.load_current() != manifest:
            raise RuntimeError("repository HEAD changed since the mutation was planned")

    @staticmethod
    def _check_stats(node, digest: str, records: int, value_bytes: int) -> None:
        if digest != node.state_sha256 or records != node.records or value_bytes != node.value_bytes:
            raise RuntimeError(
                f"rebuilt state does not match snapshot {node.snapshot}: "
                f"sha256={digest} records={records} value_bytes={value_bytes}"
            )
