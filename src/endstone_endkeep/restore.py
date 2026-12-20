"""Prepare offline, switch at process exit, import only after proving the switch."""

import ctypes
import json
import os
import shutil
from pathlib import Path
from uuid import uuid4

from .bds.model import SnapshotEntry, SnapshotManifest
from .repository.transaction import RepositoryTransaction
from .staging.raw import RawSnapshotStore


def identity(path):
    info = path.stat()
    return [info.st_dev, info.st_ino]


def world_path(root, name):
    path = root / name
    if not name or name in (".", "..", ".endkeep-restore") or path.name != name or path.resolve() != path:
        raise ValueError("Unsupported world directory")
    return path


def check_world(path):
    if not (path / "level.dat").is_file() or not (path / "db" / "CURRENT").is_file():
        raise ValueError(f"Missing world data in {path}")


class Restore:
    def __init__(self, worlds, binary):
        self.root = worlds.resolve()
        self.work = self.root / ".endkeep-restore"
        self.library = binary.with_name("endkeep-switch.dll" if os.name == "nt" else "endkeep-switch.so")
        self.plan = self.work / "plan.json"
        self.lib = None
        self.pending = None

    def prepare(self, service, snapshot, name, keep):
        live = world_path(self.root, name)
        check_world(live)
        if service.storage_root.resolve().is_relative_to(live):
            raise ValueError("Move backup storage outside the active world first")
        self.work.mkdir()
        try:
            RepositoryTransaction._write_fsync(self.work / "preparing", b"EndKeep")
            target = self.work / "new" / name
            target.parent.mkdir()
            (self.work / "old").mkdir()
            service._restore_to(snapshot, None, target)
            check_world(target)
            service._checkpoint()
            data = dict(
                name=name,
                snapshot=snapshot,
                keep=keep,
                token=uuid4().hex,
                before=identity(live),
                after=identity(target),
                storage=str(service.storage_root.resolve()),
            )
            tmp = self.work / "plan.tmp"
            RepositoryTransaction._write_fsync(tmp, json.dumps(data).encode())
            tmp.replace(self.plan)
            (self.work / "preparing").unlink()
            RawSnapshotStore._fsync_directory(self.work)
            return data
        except BaseException:
            shutil.rmtree(self.work, ignore_errors=True)
            raise

    def arm(self, data):
        name = data["name"]
        lib = ctypes.CDLL(str(self.library), mode=getattr(os, "RTLD_NODELETE", 0))
        paths = (self.root / name, self.work / "new" / name, self.work / "old" / name, self.work / data["token"])
        lib.endkeep_arm.argtypes = [ctypes.c_wchar_p if os.name == "nt" else ctypes.c_char_p] * 4
        lib.endkeep_disarm.restype = None
        if not lib.endkeep_arm(*map(str if os.name == "nt" else os.fsencode, paths)):
            raise RuntimeError("Cannot register the world switch")
        self.lib = lib
        self.pending = data

    def permit_exit(self):
        if self.pending:
            (self.work / self.pending["token"]).touch(exist_ok=False)

    def cancel(self):
        if self.lib:
            self.lib.endkeep_disarm()
        self.pending = None

    def finish(self, service):
        """Run under the writer lock, also after abnormal shutdown. Never retry a switch."""
        if not self.work.exists():
            return None
        if self.work.is_symlink() or self.work.resolve() != self.work:
            raise ValueError("Unexpected restore path")
        if not self.plan.is_file():
            # No switch can be armed until the complete plan is published.
            marker = self.work / "preparing"
            if marker.is_file() and marker.read_bytes() == b"EndKeep" and not any((self.work / "old").glob("*")):
                shutil.rmtree(self.work)
                return dict(key="interrupted")
            raise ValueError("Missing restore plan. Inspect the staging folder.")
        data = json.loads(self.plan.read_text("utf-8"))
        name = data["name"]
        live = world_path(self.root, name)
        new = self.work / "new" / name
        old = self.work / "old" / name
        if data["storage"] != str(service.storage_root.resolve()):
            raise ValueError("Restore storage path changed")
        if not isinstance(data["token"], str) or len(data["token"]) != 32 or not data["token"].isalnum():
            raise ValueError("Invalid restore marker")
        permit = self.work / data["token"]
        permitted = permit.exists()
        permit.unlink(missing_ok=True)
        if identity(live) == data["before"] and new.exists() and identity(new) == data["after"] and not old.exists():
            shutil.rmtree(self.work)
            return dict(key="switchFailed" if permitted else "interrupted")
        if identity(live) != data["after"]:
            raise ValueError(f"Inspect both worlds in {self.work} before continuing")
        previous = new if new.exists() else old
        if previous.resolve() != previous or identity(previous) != data["before"]:
            raise ValueError("Original world identity changed")
        check_world(live)
        saved = None
        if type(data["keep"]) is not bool:
            raise ValueError("Missing restore policy")
        if data["keep"]:
            check_world(previous)
            saved = self._import(service, previous, data["token"])
        # Only remove the previous world after publication or explicit opt-out.
        shutil.rmtree(self.work)
        return dict(key="restored", snapshot=data["snapshot"], saved=saved)

    def _import(self, service, previous, token):
        service.health.require_healthy()
        store = RawSnapshotStore(service.storage_root, previous.parent)
        for meta in store.raw_root.glob("*/snapshot.json"):
            if json.loads(meta.read_text("utf-8")).get("annotation", {}).get("restore_id") == token:
                return meta.parent.name
        entries = []

        def fail(error):
            raise error

        for folder, dirs, files in os.walk(previous, onerror=fail):
            for child in dirs + files:
                path = Path(folder) / child
                if path.is_symlink() or path.resolve() != path:
                    raise ValueError(f"Unsupported link in original world: {path}")
            for file in files:
                path = Path(folder) / file
                if path == previous / "db" / "LOCK":
                    continue
                entries.append(SnapshotEntry(path.relative_to(previous.parent), path.stat().st_size))
        manifest = SnapshotManifest(previous.name, tuple(sorted(entries)))
        if not service.queue.free_space_allows(manifest.total_bytes):
            raise OSError(f"Insufficient space. Original preserved in {previous}")
        store.annotation = dict(pinned=False, manual=False, restore_id=token)
        return store.publish(store.stage(manifest, scheduled_for=None)).name
