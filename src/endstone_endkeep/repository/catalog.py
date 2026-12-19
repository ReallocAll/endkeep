"""Stable display numbers and annotations shared by raw and committed backups."""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

from ..staging.metadata import load_raw_snapshot
from .manifest import ManifestStore, snapshot_order_key
from .transaction import RepositoryTransaction


class Catalog:
    def __init__(self, repo: Path):
        self.path = repo / "catalog.json"
        self.raw = repo.parent / "raw"
        self.data = json.loads(self.path.read_text("utf-8")) if self.path.exists() else {"next": 1, "entries": {}}
        self.entries = self.data["entries"]
        numbers = [item["number"] for item in self.entries.values()]
        if len(set(numbers)) != len(numbers) or self.data["next"] <= max(numbers, default=0):
            raise ValueError("Invalid backup numbering")

    @property
    def pins(self):
        return {key for key, item in self.entries.items() if item.get("pinned")}

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".tmp")
        temporary.unlink(missing_ok=True)
        RepositoryTransaction._write_fsync(temporary, json.dumps(self.data, ensure_ascii=False).encode())
        os.replace(temporary, self.path)
        ManifestStore.fsync_directory(self.path.parent)

    def rows(self, manifest, *, persist=False):
        nodes = {n.snapshot: n for n in manifest.chain} if manifest else {}
        rows = {
            k: dict(
                snapshot=k,
                world_name=n.world_name,
                captured_at=n.captured_at,
                type=n.type,
                records=n.records,
                value_bytes=n.value_bytes,
                state_sha256=n.state_sha256,
            )
            for k, n in nodes.items()
        }
        for path in self.raw.glob("*/snapshot.json"):
            folder = path.parent
            if folder.name in nodes or folder.name.startswith(".") or folder.is_symlink():
                continue
            try:
                raw = load_raw_snapshot(folder)
                meta = json.loads(path.read_text("utf-8"))
                snapshot_order_key(raw.captured_at, raw.snapshot_id)
            except (OSError, ValueError, KeyError, TypeError, RuntimeError):
                continue
            rows[folder.name] = dict(
                snapshot=folder.name,
                world_name=raw.manifest.world_name,
                captured_at=raw.captured_at,
                type="raw",
                **meta.get("annotation", {}),
            )
        changed = False
        for key in self.entries.keys() - rows.keys():
            if not (self.raw / key).exists():
                del self.entries[key]
                changed = True
        result = sorted(rows.values(), key=lambda row: snapshot_order_key(row["captured_at"], row["snapshot"]))
        for row in result:
            key = row["snapshot"]
            if key not in self.entries:
                self.entries[key] = dict(
                    number=self.data["next"],
                    name=row.get("name", ""),
                    creator=row.get("creator", ""),
                    pinned=row.get("pinned", False),
                    manual=row.get("manual", False),
                )
                self.data["next"] += 1
                changed = True
            row.update(self.entries[key])
        if persist and changed:
            self.save()
        return result

    @staticmethod
    def resolve(rows, selector):
        if selector == "latest" and rows:
            return rows[-1]
        for row in rows:
            if selector in (row["snapshot"], str(row["number"]), "#" + str(row["number"])):
                return row
        raise ValueError(f"Backup {selector} not found.")

    def edit(self, rows, action, snapshot, value=""):
        if action == "renumber":
            if len(rows) != len(self.entries):
                raise ValueError("Cannot renumber while some backups are unreadable.")
            for num, row in enumerate(rows, 1):
                self.entries[row["snapshot"]]["number"] = num
            self.data["next"] = len(rows) + 1
        elif action == "rename":
            if not value.strip():
                raise ValueError("Missing backup name.")
            self.entries[snapshot]["name"] = value.strip()
        elif action in ("pin", "unpin"):
            self.entries[snapshot]["pinned"] = action == "pin"
        else:
            raise ValueError(action)
        self.save()


def restore_raw(folder, destination, checkpoint=lambda: None):
    raw = load_raw_snapshot(folder)
    destination.mkdir(parents=True, exist_ok=False)
    try:
        for entry in raw.manifest.entries:
            checkpoint()
            parts = entry.path.parts
            if (
                len(parts) < 2
                or parts[0] != raw.manifest.world_name
                or any(p in ("..", ".") or "\\" in p or ":" in p or "/" in p for p in parts)
            ):
                raise ValueError(f"Invalid world file: {entry.path}")
            src = folder.joinpath(*parts)
            if not src.resolve().is_relative_to(folder.resolve()):
                raise ValueError(f"File outside backup: {entry.path}")
            dst = destination.joinpath(*parts[1:])
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dst)
            if dst.stat().st_size != entry.snapshot_bytes:
                raise ValueError(f"Incomplete world file: {entry.path}")
    except BaseException:
        shutil.rmtree(destination, ignore_errors=True)
        raise
