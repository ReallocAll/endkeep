from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING

from endstone_endkeep.logical.merge import hash_state

from .gc import referenced_object_hashes
from .manifest import ManifestStore, RepositoryManifest, SnapshotNode
from .objects import ObjectMetadata, ObjectStore
from .reader import RepositoryReader

if TYPE_CHECKING:
    from .native import NativeLogicalizer

type ObjectProgressCallback = Callable[[SnapshotNode, str, ObjectMetadata, int, int], None]
type StateProgressCallback = Callable[[SnapshotNode, int, int], None]


class VerificationError(RuntimeError):
    pass


@dataclass(frozen=True)
class VerifyReport:
    generation: int | None
    snapshots: int
    referenced_objects: int
    orphan_objects: int
    deep: bool


class RepositoryVerifier:
    def __init__(
        self, manifests: ManifestStore, objects: ObjectStore, *, native: NativeLogicalizer | None = None
    ) -> None:
        self.manifests = manifests
        self.objects = objects
        self.reader = RepositoryReader(objects)
        self.native = native

    def verify(
        self,
        *,
        deep: bool = False,
        object_progress: ObjectProgressCallback | None = None,
        state_progress: StateProgressCallback | None = None,
        cancel_check: Callable[[], None] | None = None,
    ) -> VerifyReport:
        manifest = self.manifests.load_current()
        if manifest is None:
            return VerifyReport(None, 0, 0, self._count_object_files(), deep)

        self.verify_structural(manifest)
        referenced = referenced_object_hashes(manifest)
        existing = {path.stem for path in self.objects.objects_root.glob("*/*.zst")}
        orphans = existing - referenced

        if deep:
            self._verify_deep(
                manifest,
                object_progress=object_progress,
                state_progress=state_progress,
                cancel_check=cancel_check,
            )

        return VerifyReport(
            generation=manifest.generation,
            snapshots=len(manifest.chain),
            referenced_objects=len(referenced),
            orphan_objects=len(orphans),
            deep=deep,
        )

    def verify_structural(self, manifest: RepositoryManifest) -> None:
        manifest.validate_chain()
        for node in manifest.chain:
            self._verify_metadata(node.object)
            self._verify_metadata(node.sidecar)

    def _verify_metadata(self, metadata: ObjectMetadata) -> None:
        if metadata.codec != "zstd":
            raise VerificationError(f"unsupported object codec: {metadata.codec}")
        if metadata.logical_bytes < 0 or metadata.compressed_bytes <= 0:
            raise VerificationError("object metadata contains invalid sizes")
        path = self.objects.path_for(metadata.logical_sha256)
        if not path.is_file():
            raise VerificationError(f"referenced object is missing: {metadata.logical_sha256}")
        if path.stat().st_size != metadata.compressed_bytes:
            raise VerificationError(
                f"compressed size mismatch for {metadata.logical_sha256}: "
                f"{path.stat().st_size} != {metadata.compressed_bytes}"
            )

    def _verify_deep(
        self,
        manifest: RepositoryManifest,
        *,
        object_progress: ObjectProgressCallback | None,
        state_progress: StateProgressCallback | None,
        cancel_check: Callable[[], None] | None,
    ) -> None:
        checked: set[str] = set()
        for node in manifest.chain:
            for role, metadata in ((node.type.upper(), node.object), ("SIDECAR", node.sidecar)):
                if metadata.logical_sha256 in checked:
                    continue

                if object_progress is not None:
                    object_progress(node, role, metadata, 0, 1)
                self.objects.verify(metadata, cancel_check=cancel_check)
                if object_progress is not None:
                    object_progress(node, role, metadata, 1, 1)
                checked.add(metadata.logical_sha256)

        for index, node in enumerate(manifest.chain):
            completed_records = 0
            if state_progress is not None:
                state_progress(node, 0, node.records)

            def advance_state(
                amount: int,
                current_node: SnapshotNode = node,
            ) -> None:
                nonlocal completed_records
                if cancel_check is not None:
                    cancel_check()
                completed_records += amount
                if state_progress is not None:
                    state_progress(
                        current_node,
                        completed_records,
                        current_node.records,
                    )

            if self.native is not None:
                prefix = RepositoryManifest(manifest.generation, manifest.chain[: index + 1])
                stats = self.native.verify_state(prefix, cancel_check=cancel_check)
                advance_state(stats.records)
            else:
                stats = hash_state(
                    self.reader.iter_state(manifest, snapshot=node.snapshot, cancel_check=cancel_check),
                    progress=advance_state if state_progress is not None or cancel_check is not None else None,
                )
            if (
                stats.sha256 != node.state_sha256
                or stats.records != node.records
                or stats.value_bytes != node.value_bytes
            ):
                raise VerificationError(f"state digest mismatch at snapshot {node.snapshot}")

    def _count_object_files(self) -> int:
        if not self.objects.objects_root.exists():
            return 0
        return sum(1 for _ in self.objects.objects_root.glob("*/*.zst"))
