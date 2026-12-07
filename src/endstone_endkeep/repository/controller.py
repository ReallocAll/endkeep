"""Plugin-owned, single-threaded repository control; no socket or Python child."""

from __future__ import annotations

import logging
import time
from dataclasses import asdict
from functools import partial
from pathlib import Path
from typing import Any

from .health import RepositoryHealth
from .lock import RepositoryLock, RepositoryLockError
from .maintenance import MaintenanceMode, RepositoryJobResult, RepositoryService
from .manifest import RepositoryManifest
from .priority import apply_priority
from .recovery import StartupRecovery


class RepositoryController(RepositoryService):
    """Only the plugin thread submits and consumes jobs.

    Repository I/O and immutable snapshot publication stay on the executor.
    The lifetime owner lock also excludes the previous release's Python worker.
    """

    def __init__(self, storage_root: Path, *, priority: str, native_binary: Path, **settings) -> None:
        super().__init__(
            storage_root, native_binary=native_binary, initializer=partial(apply_priority, priority), **settings
        )
        self.priority = priority
        self.ready = False
        self.current_request_id: str | None = None
        self._owner = RepositoryLock(storage_root / "worker-owner")
        self._owns = False
        self._manifest: RepositoryManifest | None = None
        self._raw_pending: int | None = None
        self._submit("startup", ("Recovery",), self._initialize)

    def _initialize(self) -> RepositoryJobResult:
        # A previous plugin instance may still be completing a noncancelable
        # commit, or a previous version's worker may be exiting after detach.
        deadline = time.monotonic() + 30
        while True:
            self._checkpoint()
            try:
                self._owner.__enter__()
            except RepositoryLockError:
                if time.monotonic() >= deadline:
                    raise RuntimeError("repository owner still active; stop the old worker before retrying") from None
                time.sleep(0.1)
                continue
            self._owns = True
            break
        self.health = RepositoryHealth(self.storage_root)
        with RepositoryLock(self.repo_root):
            self.release_cache_if_needed()
            report = StartupRecovery(self.storage_root, self.manifests, self.objects).run(
                preserve_committed_raw=self.health.failed
            )
        return RepositoryJobResult(kind="startup", startup=asdict(report))

    def _execute_job(self, kind: str, function, *args) -> RepositoryJobResult:
        try:
            return super()._execute_job(kind, function, *args)
        finally:
            if self._owns:
                try:
                    manifest = self.manifests.load_current()
                    pending = len(self.queue.pending())
                    self._manifest, self._raw_pending = manifest, pending
                except Exception:
                    self._manifest, self._raw_pending = None, None
                    logging.getLogger(__name__).exception("Could not refresh repository status")

    def _submit(self, kind, stages, function, *args, mode=None) -> bool:
        if kind != "startup" and not self.ready:
            return False
        return super()._submit(kind, stages, function, *args, mode=mode)

    def start_maintenance(self, mode: MaintenanceMode, *, request_id: str | None = None) -> bool:
        if not super().start_maintenance(mode):
            return False
        self.current_request_id = request_id
        return True

    @property
    def status(self) -> dict[str, Any]:
        manifest = self._manifest
        return {
            "job": self.tracker.snapshot().to_dict(),
            "health": self.health.status() if self.ready else {"status": "UNAVAILABLE", "reason": None},
            "repository": {
                "generation": manifest.generation if manifest else None,
                "snapshots": len(manifest.chain) if manifest else 0,
                "raw_pending": self._raw_pending,
            },
        }

    def list_snapshots(self) -> dict[str, Any]:
        manifest = self._manifest
        return {
            "generation": manifest.generation if manifest else None,
            "snapshots": [
                {
                    "snapshot": n.snapshot,
                    "type": n.type,
                    "captured_at": n.captured_at,
                    "records": n.records,
                    "state_sha256": n.state_sha256,
                }
                for n in (manifest.chain if manifest else ())
            ],
        }

    def plan_mutation(self, operation: str, snapshot: str) -> dict[str, Any]:
        if not self.ready or self.busy:
            raise RuntimeError("repository is busy or unavailable")
        self.health.require_healthy()
        # Actual mutation still rechecks generation under the writer lock.
        return self.plan_manifest(self._manifest, operation, snapshot)

    def refresh_after_capture(self) -> None:
        if self.ready and not self.busy and not self._closed:
            self._submit("refresh", ("Status",), lambda: RepositoryJobResult(kind="refresh"))

    def poll_result(self) -> dict | None:
        if self._future is None or not self._future.done():
            return None
        request_id = self.current_request_id
        self.current_request_id = None
        try:
            result = super().poll()
            assert result is not None
            if result.kind == "startup" and not self._closed:
                self.ready = True
            payload = asdict(result)
        except Exception as exc:
            payload = {"kind": "error", "error": f"{type(exc).__name__}: {exc}"}
        if request_id is not None:
            payload["request_id"] = request_id
        return payload

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self.ready = False
        self.tracker.request_cancel()
        future = self._future

        def release(_future=None) -> None:
            if self._owns:
                self._owner.__exit__(None, None, None)
                self._owns = False

        # No main-thread wait during a commit or native operation. Release
        # ownership only once the executor has finished all repository I/O.
        self._executor.shutdown(wait=False, cancel_futures=False)
        if future is None:
            release()
        else:
            future.add_done_callback(release)
