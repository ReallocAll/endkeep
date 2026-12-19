from __future__ import annotations

import hashlib
import os
import uuid
from collections.abc import Callable, Generator
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import BinaryIO, TypeVar

try:
    import zstandard as zstd
except ModuleNotFoundError:
    zstd = None

_T = TypeVar("_T")


@dataclass(frozen=True)
class ObjectMetadata:
    logical_sha256: str
    compressed_sha256: str
    logical_bytes: int
    compressed_bytes: int
    codec: str
    compression_level: int

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: dict) -> ObjectMetadata:
        return cls(
            logical_sha256=str(raw["logical_sha256"]),
            compressed_sha256=str(raw["compressed_sha256"]),
            logical_bytes=int(raw["logical_bytes"]),
            compressed_bytes=int(raw["compressed_bytes"]),
            codec=str(raw["codec"]),
            compression_level=int(raw["compression_level"]),
        )


class ObjectStoreError(RuntimeError):
    """Raised when immutable logical-object storage violates an integrity invariant."""


class _HashingSink:
    def __init__(self, stream: BinaryIO) -> None:
        self.stream = stream
        self.hasher = hashlib.sha256()
        self.bytes = 0

    def write(self, data: bytes) -> int:
        written = self.stream.write(data)
        if written is None:
            written = len(data)
        if written != len(data):
            raise OSError("short write to compressed object")
        self.hasher.update(data)
        self.bytes += len(data)
        return written

    def flush(self) -> None:
        self.stream.flush()

    def close(self) -> None:
        # zstandard may close its destination wrapper. The real file descriptor is
        # owned by ObjectWriter and must remain open for fsync.
        self.flush()

    def writable(self) -> bool:
        return True


class ObjectWriter:
    def __init__(self, path: Path, *, level: int, threads: int) -> None:
        self.path = path
        self.level = level
        self.threads = threads
        self._file = path.open("xb")
        self._compressed_sink = _HashingSink(self._file)
        self._compressor = zstd.ZstdCompressor(level=level, threads=threads).stream_writer(
            self._compressed_sink,
            closefd=False,
        )
        self._logical_hasher = hashlib.sha256()
        self._logical_bytes = 0
        self._finished = False

    def write(self, data: bytes) -> int:
        if self._finished:
            raise ValueError("cannot write to a finished object")
        if not isinstance(data, (bytes, bytearray, memoryview)):
            raise TypeError("logical object writes must be bytes-like")
        raw = bytes(data)
        self._logical_hasher.update(raw)
        self._logical_bytes += len(raw)
        written = self._compressor.write(raw)
        if written is None:
            return len(raw)
        return written

    def finish(self) -> ObjectMetadata:
        if self._finished:
            raise ValueError("object already finished")
        self._compressor.close()
        self._file.flush()
        os.fsync(self._file.fileno())
        self._file.close()
        self._finished = True
        return ObjectMetadata(
            logical_sha256=self._logical_hasher.hexdigest(),
            compressed_sha256=self._compressed_sink.hasher.hexdigest(),
            logical_bytes=self._logical_bytes,
            compressed_bytes=self._compressed_sink.bytes,
            codec="zstd",
            compression_level=self.level,
        )

    def abort(self) -> None:
        if not self._finished:
            try:
                self._compressor.close()
            except Exception:
                pass
            try:
                self._file.close()
            except Exception:
                pass
            self._finished = True
        self.path.unlink(missing_ok=True)


class ObjectStore:
    def __init__(
        self,
        repo_root: Path,
        *,
        compression_level: int,
        compression_threads: int,
        fault_hook: Callable[[str], None] | None = None,
    ) -> None:
        self.repo_root = repo_root
        self.objects_root = repo_root / "objects"
        self.incoming_root = repo_root / ".incoming"
        self.compression_level = compression_level
        self.compression_threads = compression_threads
        self.fault_hook = fault_hook or (lambda _point: None)
        self.adaptive_compression = False
        self.native_binary = None
        self.native_inspect: Callable[..., tuple[str, str, int, int]] | None = None

    def prepare(self) -> None:
        repo_created = not self.repo_root.exists()
        objects_created = not self.objects_root.exists()
        incoming_created = not self.incoming_root.exists()
        self.objects_root.mkdir(parents=True, exist_ok=True)
        self.incoming_root.mkdir(parents=True, exist_ok=True)
        if repo_created:
            self._fsync_directory(self.repo_root.parent)
        if objects_created or incoming_created:
            self._fsync_directory(self.repo_root)

    def create(
        self, builder: Callable[[BinaryIO], _T], *, cancel_check: Callable[[], None] | None = None
    ) -> tuple[ObjectMetadata, _T]:
        """Stream one canonical logical object, verify it, then publish it immutably."""

        self.prepare()
        incoming = self.incoming_root / f"object-{uuid.uuid4().hex}.part"
        threads = self.compression_threads
        if self.adaptive_compression:
            from .native_budget import available_memory, choose_compression_threads

            threads = choose_compression_threads(self.compression_level, threads, available_memory())
        writer = ObjectWriter(
            incoming,
            level=self.compression_level,
            threads=threads,
        )
        try:
            result = builder(writer)
            metadata = writer.finish()
            return self._publish(incoming, metadata, cancel_check=cancel_check), result
        except Exception:
            writer.abort()
            raise

    def create_precompressed(
        self,
        builder: Callable[[Path], tuple[ObjectMetadata, _T]],
        *,
        cancel_check: Callable[[], None] | None = None,
    ) -> tuple[ObjectMetadata, _T]:
        """Build a compressed object privately; retain the existing verification and publication boundary."""
        self.prepare()
        incoming = self.incoming_root / f"object-{uuid.uuid4().hex}.part"
        try:
            metadata, result = builder(incoming)
            with incoming.open("r+b") as source:
                os.fsync(source.fileno())
            return self._publish(incoming, metadata, cancel_check=cancel_check), result
        finally:
            incoming.unlink(missing_ok=True)

    def _publish(
        self,
        incoming: Path,
        metadata: ObjectMetadata,
        *,
        cancel_check: Callable[[], None] | None,
    ) -> ObjectMetadata:
        self.fault_hook("after_object_fsync")
        self.verify_path(incoming, metadata, cancel_check=cancel_check)

        target = self.path_for(metadata.logical_sha256)
        shard_created = not target.parent.exists()
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            existing = self._inspect_path(target, cancel_check=cancel_check)
            if existing[0] != metadata.logical_sha256 or existing[2] != metadata.logical_bytes:
                raise ObjectStoreError(
                    "logical object path contains different logical content; refusing to overwrite immutable object"
                )
            # Logical SHA256 is the object identity. A repository may outlive a
            # zstd upgrade or compression-setting change, so byte-identical
            # compressed frames are deliberately not required for reuse.
            metadata = ObjectMetadata(
                logical_sha256=existing[0],
                compressed_sha256=existing[1],
                logical_bytes=existing[2],
                compressed_bytes=existing[3],
                codec="zstd",
                compression_level=metadata.compression_level,
            )
            incoming.unlink()
        else:
            os.rename(incoming, target)
            self.fault_hook("after_object_rename")
            self._fsync_directory(target.parent)
            if shard_created:
                self._fsync_directory(self.objects_root)
            self.fault_hook("after_object_dir_fsync")
        return metadata

    def path_for(self, logical_sha256: str) -> Path:
        if len(logical_sha256) != 64 or any(ch not in "0123456789abcdef" for ch in logical_sha256):
            raise ObjectStoreError(f"invalid logical SHA256: {logical_sha256!r}")
        return self.objects_root / logical_sha256[:2] / f"{logical_sha256}.zst"

    @contextmanager
    def open_logical(self, metadata: ObjectMetadata) -> Generator[BinaryIO]:
        if metadata.codec != "zstd":
            raise ObjectStoreError(f"unsupported object codec: {metadata.codec}")
        path = self.path_for(metadata.logical_sha256)
        if zstd is None:
            import subprocess

            if self.native_binary is None:
                raise ObjectStoreError("Missing native engine")
            with subprocess.Popen([str(self.native_binary), "--unpack", str(path)], stdout=subprocess.PIPE) as proc:
                try:
                    yield proc.stdout
                finally:
                    proc.stdout.close()
                if proc.wait():
                    raise ObjectStoreError("Native decompression failed")
            return
        source = path.open("rb")
        reader = zstd.ZstdDecompressor().stream_reader(source, closefd=False)
        try:
            yield reader
        finally:
            reader.close()
            source.close()

    def verify(self, metadata: ObjectMetadata, *, cancel_check: Callable[[], None] | None = None) -> None:
        self.verify_path(self.path_for(metadata.logical_sha256), metadata, cancel_check=cancel_check)

    def verify_path(
        self, path: Path, metadata: ObjectMetadata, *, cancel_check: Callable[[], None] | None = None
    ) -> None:
        if metadata.codec != "zstd":
            raise ObjectStoreError(f"unsupported object codec: {metadata.codec}")
        actual = self._inspect_path(path, cancel_check=cancel_check)
        expected = (
            metadata.logical_sha256,
            metadata.compressed_sha256,
            metadata.logical_bytes,
            metadata.compressed_bytes,
        )
        if actual != expected:
            raise ObjectStoreError(f"object verification failed for {path}")

    def _inspect_path(self, path: Path, *, cancel_check: Callable[[], None] | None = None) -> tuple[str, str, int, int]:
        if self.native_inspect is not None:
            return self.native_inspect(path, cancel_check)
        return self._inspect_python(path, cancel_check=cancel_check)

    @staticmethod
    def _inspect_python(path: Path, *, cancel_check: Callable[[], None] | None = None) -> tuple[str, str, int, int]:
        compressed_hasher = hashlib.sha256()
        logical_hasher = hashlib.sha256()
        compressed_bytes = 0
        logical_bytes = 0

        with path.open("rb") as source:
            while True:
                if cancel_check is not None:
                    cancel_check()
                chunk = source.read(1024 * 1024)
                if not chunk:
                    break
                compressed_hasher.update(chunk)
                compressed_bytes += len(chunk)

        with path.open("rb") as source:
            reader = zstd.ZstdDecompressor().stream_reader(source)
            try:
                while True:
                    if cancel_check is not None:
                        cancel_check()
                    chunk = reader.read(1024 * 1024)
                    if not chunk:
                        break
                    logical_hasher.update(chunk)
                    logical_bytes += len(chunk)
            finally:
                reader.close()

        return (
            logical_hasher.hexdigest(),
            compressed_hasher.hexdigest(),
            logical_bytes,
            compressed_bytes,
        )

    @staticmethod
    def _fsync_directory(path: Path) -> None:
        flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
        try:
            fd = os.open(path, flags)
        except OSError:
            if os.name == "posix":
                raise
            return
        try:
            try:
                os.fsync(fd)
            except OSError:
                # Windows CRT descriptors do not support directory fsync.
                # Data-file fsync and atomic rename remain mandatory.
                if os.name == "posix":
                    raise
        finally:
            os.close(fd)
