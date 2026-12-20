"""Subprocess integration for the native logical data path."""

from __future__ import annotations

import json
import logging
import os
import subprocess
import tempfile
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

from ..logical.format import BaseStats
from ..logical.merge import StateStats
from .latest_cache import LatestStateCache
from .manifest import RepositoryManifest
from .native_budget import available_memory, choose_compression_threads, choose_fanin
from .objects import ObjectMetadata, ObjectStore
from .priority import native_process_options
from .progress import JobCancelled

RESTORE_PROFILES = ("fast", "balanced", "compact")
DEFAULT_RESTORE_PROFILE = "fast"


def native_executable_name() -> str:
    return "endkeep-replay.exe" if os.name == "nt" else "endkeep-replay"


def discover_native_binary(explicit: Path | None = None, *, adjacent: Path | None = None) -> Path | None:
    """Find the executable shipped with an installed wheel or standalone bundle."""
    if explicit is not None:
        return explicit.resolve(strict=True)
    override = os.environ.get("ENDKEEP_NATIVE_BINARY")
    if override:
        return Path(override).resolve(strict=True)
    if adjacent is not None:
        path = adjacent / "bin" / native_executable_name()
        if not path.exists():
            path = adjacent / native_executable_name()
        if not path.is_file():
            raise FileNotFoundError(f"Missing {path.name}. Copy the bin folder alongside endkeep.py.")
        if os.name == "posix" and not os.access(path, os.X_OK):
            path.chmod(path.stat().st_mode | 0o100)
        return path.resolve(strict=True)
    bundled = Path(__file__).resolve().parents[1] / "bin" / native_executable_name()
    return bundled if bundled.is_file() else None


def validate_restore_profile(profile: str | None, native_available: bool) -> None:
    if profile is None:
        return
    if profile not in RESTORE_PROFILES:
        raise ValueError(f"unknown restore profile: {profile}")
    if not native_available:
        raise ValueError("restore profiles require the native data engine")


def windows_fanin(fanin: int, paths: list[Path]) -> int:
    # Reserve room for the executable, destination, options, BASE and the
    # additional bridge inputs. Count quoted UTF-16 units, not characters.
    longest = max(len(subprocess.list2cmdline([str(path)]).encode("utf-16-le")) // 2 + 1 for path in paths)
    return min(fanin, max(2, 30000 // longest - 8))


class NativeLogicalizer:
    def __init__(
        self, binary: Path, objects: ObjectStore, *, fanin: int | None = None, cache: LatestStateCache | None = None
    ) -> None:
        if fanin is not None and fanin < 2:
            raise ValueError("native fan-in must be at least two")
        self.binary = binary.resolve(strict=True)
        self.objects = objects
        self.fanin = fanin
        self.cache = cache
        objects.native_inspect = self.inspect_object
        objects.native_binary = self.binary

    def run(self, arguments: list[str], cancel_check: Callable[[], None] | None) -> dict:
        read_fd, write_fd = os.pipe()
        # Keep the write end open until the native process is reaped. It is
        # non-inheritable, so a killed controller closes the engine's stdin.
        with os.fdopen(read_fd, "rb") as parent_read, os.fdopen(write_fd, "wb"):
            with subprocess.Popen(
                [str(self.binary), "--parent-watch", *arguments],
                stdin=parent_read,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                **native_process_options(),
            ) as process:
                try:
                    while True:
                        if cancel_check is not None:
                            cancel_check()
                        try:
                            stdout, stderr = process.communicate(timeout=0.25)
                            break
                        except subprocess.TimeoutExpired:
                            continue
                except BaseException:
                    process.kill()
                    process.communicate()
                    raise
        if process.returncode:
            raise RuntimeError(f"native logicalizer failed ({process.returncode}): {stderr.strip()}")
        if cancel_check is not None:
            cancel_check()
        return json.loads(stdout)

    def inspect_object(self, path: Path, cancel_check: Callable[[], None] | None) -> tuple[str, str, int, int]:
        result = self.run(["--inspect-object", str(path)], cancel_check)
        return (
            result["logical_sha256"],
            result["compressed_sha256"],
            result["logical_bytes"],
            result["compressed_bytes"],
        )

    @contextmanager
    def history(
        self,
        manifest: RepositoryManifest | None,
        work: Path,
        cancel_check: Callable[[], None] | None,
    ) -> Iterator[list[Path]]:
        if manifest is None:
            yield []
            return
        for node in manifest.chain:
            if node.object.codec != "zstd":
                raise ValueError(f"unsupported object codec: {node.object.codec}")
        paths = [self.objects.path_for(node.object.logical_sha256) for node in manifest.chain]
        base, *deltas = paths
        fanin = self.fanin or choose_fanin(deltas, available_memory())
        if os.name == "nt":
            fanin = windows_fanin(fanin, [self.binary, work / "native-runs-xxxxxxxx" / "run-999999-999999.zst", *paths])
        if len(deltas) <= fanin:
            yield paths
            return
        work.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="native-runs-", dir=work) as root:
            directory = Path(root)
            generated: set[Path] = set()
            level = 0
            while len(deltas) > fanin:
                next_level = []
                for i in range(0, len(deltas), fanin):
                    group = deltas[i : i + fanin]
                    if len(group) == 1:
                        next_level.extend(group)
                        continue
                    target = directory / f"run-{level}-{i}.zst"
                    self.run(["--summarize", str(target), *map(str, group)], cancel_check)
                    generated.add(target)
                    for path in group:
                        if path in generated:
                            path.unlink()
                            generated.remove(path)
                    next_level.append(target)
                deltas = next_level
                level += 1
            yield [base, *deltas]

    def create(
        self,
        db: Path,
        manifest: RepositoryManifest | None,
        *,
        cancel_check: Callable[[], None] | None = None,
    ) -> tuple[ObjectMetadata, dict]:
        def build(path: Path) -> tuple[ObjectMetadata, dict]:
            result = None
            if self.cache is not None:
                if manifest is None:
                    self.cache.discard()
                else:
                    cached = self.cache.find(manifest.chain[-1])
                    if cached is not None:
                        try:
                            result = self._build(
                                path, db, manifest, "--logicalize-linked-cache", [cached], cancel_check
                            )
                        except JobCancelled:
                            raise
                        except (OSError, RuntimeError, ValueError):
                            logging.getLogger(__name__).warning(
                                "latest-state cache rejected; replaying repository", exc_info=True
                            )
                            path.unlink(missing_ok=True)
                            self.cache.discard()
            if result is None:
                with self.history(manifest, db.parent, cancel_check) as history:
                    result = self._build(path, db, manifest, "--logicalize-linked", history, cancel_check)
            return (
                ObjectMetadata(
                    logical_sha256=result["logical_sha256"],
                    compressed_sha256=result["compressed_sha256"],
                    logical_bytes=result["logical_bytes"],
                    compressed_bytes=result["compressed_bytes"],
                    codec="zstd",
                    compression_level=self.objects.compression_level,
                ),
                result,
            )

        # ObjectStore failures must propagate, not be retried as cache failures.
        return self.objects.create_precompressed(build, cancel_check=cancel_check)

    def _build(
        self,
        path: Path,
        db: Path,
        manifest: RepositoryManifest | None,
        mode: str,
        inputs: list[Path],
        cancel_check: Callable[[], None] | None,
    ) -> dict:
        threads = choose_compression_threads(
            self.objects.compression_level, self.objects.compression_threads, available_memory()
        )
        result = self.run(
            [
                mode,
                str(db.parent.parent / "ranges.idx") if self.cache else "-",
                str(path),
                str(db),
                str(self.objects.compression_level),
                str(threads),
                *map(str, inputs),
            ],
            cancel_check,
        )
        if manifest is not None:
            tail = manifest.chain[-1]
            if (result["previous_sha256"], result["previous_records"], result["previous_value_bytes"]) != (
                tail.state_sha256,
                tail.records,
                tail.value_bytes,
            ):
                raise RuntimeError("native previous state does not match repository tail")
        result["compression_threads"] = threads
        return result

    def restore_database(
        self,
        destination: Path,
        manifest: RepositoryManifest,
        *,
        profile: str | None = None,
        cancel_check: Callable[[], None] | None = None,
    ) -> dict:
        validate_restore_profile(profile, True)
        profile = profile or DEFAULT_RESTORE_PROFILE
        if destination.exists():
            raise FileExistsError(destination)
        destination.parent.mkdir(parents=True, exist_ok=True)
        with self.history(manifest, destination.parent, cancel_check) as history:
            result = self.run(
                ["--restore-profile", str(destination), str(4 * 1024**2), profile, *map(str, history)],
                cancel_check,
            )
        tail = manifest.chain[-1]
        if (result["sha256"], result["records"], result["value_bytes"]) != (
            tail.state_sha256,
            tail.records,
            tail.value_bytes,
        ):
            raise RuntimeError("native restore state does not match repository")
        return result

    def verify_state(
        self,
        manifest: RepositoryManifest,
        *,
        cancel_check: Callable[[], None] | None = None,
    ) -> StateStats:
        work = self.objects.incoming_root
        with self.history(manifest, work, cancel_check) as history:
            result = self.run(list(map(str, history)), cancel_check)
        return StateStats(result["records"], result["value_bytes"], result["sha256"])

    def materialize_base(
        self,
        manifest: RepositoryManifest,
        *,
        cancel_check: Callable[[], None] | None = None,
    ) -> tuple[ObjectMetadata, BaseStats]:
        work = self.objects.incoming_root
        with self.history(manifest, work, cancel_check) as history:

            def build(path: Path) -> tuple[ObjectMetadata, BaseStats]:
                threads = choose_compression_threads(
                    self.objects.compression_level, self.objects.compression_threads, available_memory()
                )
                result = self.run(
                    [
                        "--materialize-base",
                        str(path),
                        str(self.objects.compression_level),
                        str(threads),
                        *map(str, history),
                    ],
                    cancel_check,
                )
                tail = manifest.chain[-1]
                if (result["sha256"], result["records"], result["value_bytes"]) != (
                    tail.state_sha256,
                    tail.records,
                    tail.value_bytes,
                ):
                    raise RuntimeError("native rollover state does not match retained snapshot")
                return (
                    ObjectMetadata(
                        logical_sha256=result["logical_sha256"],
                        compressed_sha256=result["compressed_sha256"],
                        logical_bytes=result["logical_bytes"],
                        compressed_bytes=result["compressed_bytes"],
                        codec="zstd",
                        compression_level=self.objects.compression_level,
                    ),
                    BaseStats(result["records"], result["value_bytes"], result["sha256"]),
                )

            return self.objects.create_precompressed(build, cancel_check=cancel_check)

    def bridge(
        self,
        manifest: RepositoryManifest,
        index: int,
        *,
        cancel_check: Callable[[], None] | None = None,
    ) -> ObjectMetadata:
        work = self.objects.incoming_root
        prefix = RepositoryManifest(manifest.generation, manifest.chain[:index])
        predecessor, successor = manifest.chain[index - 1], manifest.chain[index + 1]
        adjacent = [self.objects.path_for(node.object.logical_sha256) for node in manifest.chain[index : index + 2]]
        with self.history(prefix, work, cancel_check) as history:

            def build(path: Path) -> tuple[ObjectMetadata, None]:
                threads = choose_compression_threads(
                    self.objects.compression_level, self.objects.compression_threads, available_memory()
                )
                result = self.run(
                    [
                        "--bridge",
                        str(path),
                        str(self.objects.compression_level),
                        str(threads),
                        *map(str, history),
                        *map(str, adjacent),
                    ],
                    cancel_check,
                )
                if (result["previous_sha256"], result["previous_records"], result["previous_value_bytes"]) != (
                    predecessor.state_sha256,
                    predecessor.records,
                    predecessor.value_bytes,
                ):
                    raise RuntimeError("native bridge predecessor mismatch")
                if (result["sha256"], result["records"], result["value_bytes"]) != (
                    successor.state_sha256,
                    successor.records,
                    successor.value_bytes,
                ):
                    raise RuntimeError("native bridge successor mismatch")
                return ObjectMetadata(
                    logical_sha256=result["logical_sha256"],
                    compressed_sha256=result["compressed_sha256"],
                    logical_bytes=result["logical_bytes"],
                    compressed_bytes=result["compressed_bytes"],
                    codec="zstd",
                    compression_level=self.objects.compression_level,
                ), None

            metadata, _ = self.objects.create_precompressed(build, cancel_check=cancel_check)
            return metadata
