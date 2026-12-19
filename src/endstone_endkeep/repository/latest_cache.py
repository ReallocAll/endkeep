"""Non-authoritative latest-state cache, populated only after repository commit."""

from __future__ import annotations

import json
import logging
import shutil
from pathlib import Path

from .manifest import SnapshotNode

_LOG = logging.getLogger(__name__)


class LatestStateCache:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.database = root / "db"
        self.marker = root / "state.json"

    @staticmethod
    def identity(node: SnapshotNode) -> dict:
        return {"snapshot": node.snapshot, "state_sha256": node.state_sha256, "world_name": node.world_name}

    def find(self, node: SnapshotNode) -> Path | None:
        try:
            if self.database.is_dir() and json.loads(self.marker.read_text()) == self.identity(node):
                return self.database
        except (OSError, ValueError):
            pass
        self.discard()
        return None

    def discard(self) -> None:
        try:
            shutil.rmtree(self.root)
        except FileNotFoundError:
            pass
        except OSError:
            _LOG.warning("could not discard latest-state cache", exc_info=True)

    def remember(self, database: Path, node: SnapshotNode) -> None:
        # This directory is expendable. A crash before the marker is written
        # leaves a cache miss, not a repository recovery operation.
        self.discard()
        try:
            self.root.mkdir(parents=True, exist_ok=False)
            database.rename(self.database)
            index = database.parent.parent / "ranges.idx"
            if index.is_file():
                index.rename(self.root / index.name)
            self.marker.write_text(json.dumps(self.identity(node)), encoding="utf-8")
        except OSError:
            _LOG.warning("could not retain latest-state cache", exc_info=True)
            self.discard()
