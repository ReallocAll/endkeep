from __future__ import annotations

import shutil
import time
from dataclasses import dataclass
from datetime import datetime
from importlib.metadata import version
from pathlib import Path
from typing import Any, override

from endstone.command import Command, CommandSender
from endstone.metrics import Metrics
from endstone.plugin import Plugin

from .alerts import Alerts
from .config import ConfigError, EndKeepConfig, reconcile_config_file
from .coordinator import CaptureCoordinator
from .messages import Messages, tr
from .repository.catalog import Catalog
from .repository.controller import RepositoryController
from .repository.lock import RepositoryLock
from .repository.native import RESTORE_PROFILES, discover_native_binary
from .restore import Restore
from .scheduler import EndKeepScheduler, ScheduleEvent, SchedulerState
from .staging.raw import RawSnapshotStore
from .ui import details, label, line, menu, summary

HELP = {
    "help": ("help [command]", "help restore"),
    "create": ("create [name]", "create Before update"),
    "list": ("list [page] OR list <manual/pinned/YYYY-MM-DD> [page] OR list all", "list pinned 2"),
    "find": ("find <YYYY-MM-DD> [HH:MM]", "find 2026-12-19 16:30"),
    "info": ("info <id>", "info 42"),
    "rename": ("rename <id> <name>", "rename 42 Winter"),
    "pin": ("pin <id>", "pin 42"),
    "unpin": ("unpin <id>", "unpin 42"),
    "delete": ("delete <id>", "delete 42"),
    "rollover": ("rollover <id>", "rollover 42"),
    "renumber": ("renumber", "renumber"),
    "prune": ("prune", "prune"),
    "export": ("export <id> [fast/balanced/compact]", "export 42"),
    "verify": ("verify [deep]", "verify deep"),
    "maintenance": ("maintenance [full]", "maintenance full"),
    "stats": ("stats", "stats"),
    "status": ("status", "status"),
    "reload": ("reload", "reload"),
    "gui": ("gui", "gui"),
    "confirm": ("confirm", "confirm"),
    "cancel": ("cancel", "cancel"),
    "freeze": ("freeze", "freeze"),
    "unfreeze": ("unfreeze", "unfreeze"),
    "restore": ("restore <id>", "restore 42"),
}


def format_size(n):
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if n < 1024 or unit == "TiB":
            return f"{n:.1f} {unit}" if n else "0 B"
        n /= 1024


@dataclass(frozen=True)
class PendingMutation:
    operation: str
    snapshot: str
    generation: int
    revision: int = 0


class EndKeepPlugin(Plugin):
    prefix = "EndKeep"
    api_version = "0.11"

    BSTATS_PLUGIN_ID = 34593

    commands = {
        "backup": {
            "description": "Manage EndKeep backups",
            "usages": [
                "/backup",
                "/backup (status|stats|gui|prune|renumber|cancel|reload|confirm)<action: EndKeepBackupAction>",
                "/backup (freeze|unfreeze)<action: EndKeepFreeze>",
                "/backup (help)<action: EndKeepHelp> [topic: message]",
                "/backup (create)<action: EndKeepCreate> [name: message]",
                "/backup (list)<action: EndKeepListAction> [filter: message]",
                "/backup (find)<action: EndKeepFind> <time: message>",
                "/backup (rename)<action: EndKeepRename> <snapshotAndName: message>",
                "/backup (verify)<action: EndKeepVerifyAction> (deep)[mode: EndKeepVerifyMode]",
                "/backup (maintenance)<action: EndKeepMaintenanceAction> (full)[mode: EndKeepMaintenanceMode]",
                "/backup (restore)<action: EndKeepRestore> <snapshot: message>",
                "/backup (delete|rollover|pin|unpin|info)<action: EndKeepMutationAction> <snapshot: message>",
                "/backup (export)<action: EndKeepExportAction> <snapshotAndProfile: message>",
            ],
            "permissions": ["endkeep.admin"],
        }
    }

    permissions = {
        "endkeep.admin": {
            "description": "Allow administrative EndKeep backup operations.",
            "default": "op",
        }
    }

    def __init__(self) -> None:
        super().__init__()
        self._runtime_config: EndKeepConfig | None = None
        self._capture: CaptureCoordinator | None = None
        self._repository: RepositoryController | None = None
        self._clock: EndKeepScheduler | None = None
        self._schedule_tick_counter = 0
        self._storage_root: Path | None = None
        self._pending_capture = False
        self._pending_capture_scheduled_for: str | None = None
        self._pending_capture_required_bytes = 0
        self._pending_mutations: dict[str, PendingMutation] = {}
        self._active = False
        self._recipient = None
        self._mutation_label = ""
        self._capture_sender = None
        self._freeze_request = None
        self._restoring = False
        self._freeze_lock = None
        self._metrics: Metrics | None = None

    @override
    def on_enable(self) -> None:
        self.save_default_config()
        try:
            self._reconcile_and_reload_config()
            self._configure_runtime()
        except Exception as exc:
            self.logger.critical(f"Failed to enable EndKeep: {exc}")
            return

        self.server.scheduler.run_task(self, self._tick, delay=1, period=1)
        self._start_metrics()
        self.logger.info(tr(self, None, "enabled"))

    @override
    def on_disable(self) -> None:
        try:
            if getattr(self, "_repository", None) and self._repository.restore.pending:
                try:
                    self._repository.restore.permit_exit()
                except OSError as exc:
                    self._repository.restore.cancel()
                    self.logger.error(str(exc))
            self._close_runtime()
        finally:
            self._stop_metrics()
        self.logger.info(tr(self, None, "disabled"))

    def _start_metrics(self) -> None:
        if self._metrics is not None:
            return
        try:
            self._metrics = Metrics(self, self.BSTATS_PLUGIN_ID)
        except Exception as exc:
            self.logger.warning(f"Could not initialize bStats metrics (backup features unaffected): {exc}")

    def _stop_metrics(self) -> None:
        metrics = self._metrics
        self._metrics = None
        if metrics is None:
            return
        try:
            metrics.shutdown()
        except Exception as exc:
            self.logger.warning(f"Could not shut down bStats metrics cleanly: {exc}")

    @override
    def on_command(self, sender: CommandSender, command: Command, args: list[str]) -> bool:
        if command.name != "backup":
            return False
        return EndKeepPlugin.dispatch_backup(self, sender, args)

    def create_backup(self, sender, name, pinned):
        if not (self._restoring or self._freeze_lock or self._freeze_request is not None) and self._request_capture(
            scheduled_for=None
        ):
            self._raw_store.annotation = dict(name=name.strip(), manual=True, creator=sender.name, pinned=pinned)
            self._capture_sender = sender
            sender.send_message(tr(self, sender, "start"))
        else:
            sender.send_error_message(tr(self, sender, "busy"))

    def dispatch_backup(self, sender, args):
        def t(key, **kw):
            return tr(self, sender, key, **kw)

        action = args[0] if args else ("gui" if hasattr(sender, "send_form") else "overview")

        def invalid():
            sender.send_error_message(t("usageHint", command=action))
            return True

        # An invalid replacement must not leave a different deletion armed.
        if action in ("delete", "rollover", "renumber", "restore"):
            self._pending_mutations.pop(self._confirmation_sender_key(sender), None)
        repo = self._repository
        if action == "help":
            topic = " ".join(args[1:]).strip().lower()
            if not topic:
                sender.send_message(t("commandList"))
            elif topic in HELP:
                usage, example = HELP[topic]
                sender.send_message(t("topicHelp", description=t("usage_" + topic), usage=usage, example=example))
            else:
                sender.send_error_message(t("unknownTopic"))
            return True
        if getattr(self, "_restoring", False) and action not in (
            "status",
            "overview",
            "gui",
            "info",
            "list",
            "find",
            "cancel",
        ):
            sender.send_error_message(t("waiting" if repo.restore.pending else "preparing"))
            return True
        if action in ("freeze", "unfreeze"):
            if repo is None or not repo.ready:
                sender.send_error_message(t("busy"))
            elif action == "unfreeze":
                if self._freeze_lock:
                    self._release_freeze()
                    sender.send_message(t("unfrozen"))
                else:
                    sender.send_error_message(t("notFrozen"))
            elif self._freeze_lock or self._freeze_request is not None:
                sender.send_message(t("frozen" if self._freeze_lock else "freezing"))
            else:
                self._freeze_request = sender
                if not self._try_freeze():
                    sender.send_message(t("freezing"))
            return True
        if (
            getattr(self, "_freeze_lock", None) or getattr(self, "_freeze_request", None) is not None
        ) and action not in ("cancel", "info", "list", "find", "status", "overview", "gui"):
            sender.send_error_message(t("frozen" if self._freeze_lock else "freezing"))
            return True
        if action == "reload":
            self._command_reload(sender)
            return True
        if action == "confirm":
            if len(args) != 1:
                return invalid()
            self._command_confirm(sender)
            return True
        if repo is None or not repo.ready:
            sender.send_error_message(t("busy"))
            return True
        if action == "gui":
            if hasattr(sender, "send_form"):
                menu(self, sender)
            else:
                sender.send_error_message(t("guiOnly"))
            return True
        if action == "overview":
            sender.send_message(
                f"EndKeep {version('endstone-endkeep')} · " + summary(self, sender) + "\n" + t("overview")
            )
            return True
        if action == "stats":
            if self._pending_capture or self._capture.busy or not repo.stats():
                sender.send_error_message(t("busy"))
            else:
                self._recipient = sender
            return True
        if action == "status":
            self._send_status(sender)
            return True
        if action == "create":
            self.create_backup(sender, " ".join(args[1:]), self._runtime_config.capture.pin_manual)
            return True
        if action in ("list", "rename", "info", "pin", "unpin", "delete", "rollover", "restore"):
            args = [action, *" ".join(args[1:]).split(maxsplit=1)]
        if action == "list":
            if len(args) > 3 or len(args) == 3 and args[1].lstrip("-").isdigit():
                return invalid()
            self._command_list(sender, *args[1:])
            return True
        if action == "export":
            args = ["export", *" ".join(args[1:]).split()]
        if action == "find" and len(args) > 1:
            try:
                target = datetime.fromisoformat(" ".join(args[1:])).astimezone()
            except ValueError:
                sender.send_error_message(t("date"))
                return True
            match = next(
                (r for r in reversed(repo.rows) if datetime.fromisoformat(r["captured_at"]).astimezone() <= target),
                None,
            )
            sender.send_message(line(match) if match else t("empty"))
            return True
        if action == "prune":
            sender.send_message(t("prune", count=repo.prune_count()))
            return True
        if action == "renumber":
            self._command_mutation(sender, "renumber", "all")
            return True
        if action in ("delete", "rollover", "restore", "info", "export", "rename", "pin", "unpin"):
            if (
                len(args) < 2
                or (action == "rename" and len(args) != 3)
                or (action not in ("export", "rename") and len(args) != 2)
            ):
                return invalid()
            try:
                row = Catalog.resolve(repo.rows, args[1])
            except ValueError:
                sender.send_error_message(t("missing", id=args[1]))
                return True
            args = [action, row["snapshot"], *args[2:]]
            if action == "info":
                sender.send_message(details(self, sender, row))
                return True
            if action == "rename" and not " ".join(args[2:]).strip():
                sender.send_error_message(t("missingName"))
                return True
            if action in ("rename", "pin", "unpin"):
                if self._capture.busy or self._pending_capture or not repo.edit(action, args[1], " ".join(args[2:])):
                    sender.send_error_message(t("busy"))
                else:
                    self._mutation_label = f"#{row['number']}"
                    self._recipient = sender
                return True
        if action == "maintenance":
            full = len(args) == 2 and args[1] == "full"
            if len(args) > 2 or (len(args) == 2 and not full):
                return invalid()
            self._command_maintenance(sender, full=full)
            return True
        if action == "verify":
            deep = len(args) == 2 and args[1] == "deep"
            if len(args) > 2 or (len(args) == 2 and not deep):
                return invalid()
            self._command_verify(sender, deep=deep)
            return True
        if action in ("delete", "rollover", "restore"):
            if len(args) != 2:
                return invalid()
            self._command_mutation(sender, action, args[1])
            return True
        if action == "export":
            if len(args) not in (2, 3) or (len(args) == 3 and args[2] not in RESTORE_PROFILES):
                return invalid()
            self._command_export(sender, args[1], args[2] if len(args) == 3 else None)
            return True
        if action == "cancel":
            self._command_cancel(sender)
            return True
        return invalid() if action in HELP else False

    def _reconcile_and_reload_config(self) -> None:
        path = Path(self.data_folder) / "config.toml"
        changed = reconcile_config_file(path)
        self.reload_config()
        if changed:
            self.logger.info(tr(self, None, "updated"))

    def _configure_runtime(self, runtime_config: EndKeepConfig | None = None) -> None:
        config = runtime_config or EndKeepConfig.from_mapping(self.config)
        self.messages = Messages(Path(self.data_folder) / "languages", config.language, self.logger.warning)
        storage_root = config.storage.path
        if not storage_root.is_absolute():
            storage_root = Path.cwd() / storage_root
        storage_root = storage_root.resolve()
        storage_root.mkdir(parents=True, exist_ok=True)

        binary = discover_native_binary()
        if binary is None:
            raise RuntimeError("EndKeep native engine is missing; install the platform wheel")
        settings = {
            "export_path": config.storage.export_path.absolute(),
            "compression_level": config.logical.compression_level,
            "compression_threads": config.logical.compression_threads,
            "cache_latest_state": config.logical.cache_latest_state,
            "max_pending": config.raw.max_pending,
            "max_age_days": config.raw.max_age_days,
            "min_free_space_gib": config.storage.min_free_space_gib,
            "keep_days": config.retention.keep_days,
            "keep_last": config.retention.keep_last,
            "verify_mode": config.verify.mode,
        }
        min_free_bytes = config.storage.min_free_space_gib * 1024**3

        def free_space_allows(additional_bytes: int = 0) -> bool:
            free = shutil.disk_usage(storage_root).free
            return free - additional_bytes >= min_free_bytes

        source_root = (Path.cwd() / "worlds").resolve()
        raw_store = RawSnapshotStore(storage_root, source_root)
        self._raw_store = raw_store
        self._alerts = Alerts(self, Path(self.data_folder) / "alerts.json", enabled=config.notify_admins)
        capture = CaptureCoordinator(
            self,
            raw_store,
            space_guard=free_space_allows,
            space_recovery=self._request_capture_space_recovery,
        )
        clock = EndKeepScheduler(
            config,
            SchedulerState(storage_root / "scheduler-state.json"),
            self._dispatch_schedule_event,
        )

        repository = RepositoryController(
            storage_root,
            priority=config.worker.priority,
            native_binary=binary,
            restore=Restore(source_root, binary),
            **settings,
        )
        self._pending_mutations.clear()
        self._restoring = False
        self._runtime_config = config
        self._storage_root = storage_root
        self._repository = repository
        self._capture = capture
        self._clock = clock
        self._pending_capture = False
        self._pending_capture_scheduled_for = None
        self._pending_capture_required_bytes = 0
        self._schedule_tick_counter = 0
        self._alert_ticks = 0

    def _try_freeze(self):
        repo = self._repository
        if repo.busy or self._capture.busy or self._pending_capture:
            return False
        sender, self._freeze_request = self._freeze_request, None
        try:
            self._freeze_lock = RepositoryLock(repo.repo_root).__enter__()
        except (OSError, RuntimeError) as exc:
            self._notify(sender, "failed", error=exc)
        else:
            self._notify(sender, "frozen")
        return True

    def _release_freeze(self):
        self._freeze_request = None
        if self._freeze_lock:
            self._freeze_lock.__exit__(None, None, None)
            self._freeze_lock = None

    def _close_runtime(self) -> None:
        if getattr(self, "_freeze_lock", None) or getattr(self, "_freeze_request", None) is not None:
            self._release_freeze()
        capture, repository = self._capture, self._repository
        self._capture = None
        self._repository = None
        self._pending_mutations.clear()
        self._clock = None
        self._clear_pending_capture()
        try:
            if capture is not None:
                capture.close()
        finally:
            if repository is not None:
                repository.close()

    def _fault(self, task, reason=None):
        if self._alerts:
            self._alerts.set(task, reason)

    def _tick(self) -> None:
        self._alert_ticks = (self._alert_ticks + 1) % 40
        if self._alerts and self._alert_ticks == 0:
            self._alerts.deliver()
        capture, repository = self._capture, self._repository
        if (
            self._runtime_config
            and self._runtime_config.capture.skip_if_inactive
            and not self._active
            and self.server.online_players
        ):
            self._active = True
        if capture is not None:
            was_busy = capture.busy
            capture.pump()
            if was_busy and not capture.busy and repository is not None:
                repository.refresh_after_capture()

        if repository is not None:
            result = repository.poll_result()
            if result is not None:
                try:
                    self._handle_repository_result(result)
                except Exception as exc:
                    self.logger.error(f"REPOSITORY FAILURE: failed to handle repository result: {exc}")
                    self._clear_pending_capture()
            if self._pending_capture and repository.ready and not repository.busy:
                try:
                    repository.start_pre_capture(required_bytes=self._pending_capture_required_bytes)
                except Exception as exc:
                    self._fault("capture", "failed")
                    self.logger.error(f"REPOSITORY FAILURE: pre-capture checks failed: {exc}")
                    self._clear_pending_capture()

        if self._restoring:
            return
        if self._freeze_request is not None:
            self._try_freeze()
            return
        if self._freeze_lock:
            return
        self._dispatch_pending_maintenance()
        self._schedule_tick_counter += 1
        if self._schedule_tick_counter < 200:
            return
        self._schedule_tick_counter = 0
        config, clock = self._runtime_config, self._clock
        if config is None or clock is None or not config.enabled or repository is None or not repository.ready:
            return
        try:
            clock.tick()
        except Exception as exc:
            self.logger.error(f"Scheduler failure: {exc}")

    def _dispatch_schedule_event(self, event: ScheduleEvent) -> bool:
        if event.kind == "capture":
            if self._runtime_config.capture.skip_if_inactive and not self._active and self._repository.rows:
                return True
            accepted = self._request_capture(scheduled_for=event.configured_time)
            if accepted:
                self._raw_store.annotation = dict(manual=False, pinned=False, name="", creator="")
                self._capture_sender = None
            if not accepted:
                self._fault("capture", "busy")
                self.logger.error(f"CAPTURE FAILURE: scheduled capture {event.configured_time} could not be accepted")
            return accepted

        repository = self._repository
        capture = self._capture
        if repository is None or event.maintenance_mode is None:
            return False
        if repository.status.get("health", {}).get("status") == "FAILED":
            return False
        if (capture is not None and capture.busy) or self._pending_capture:
            return False

        if event.request_id is not None and repository.current_request_id == event.request_id:
            return True
        current_job = repository.status.get("job", {})
        if repository.busy and current_job.get("kind") == "maintenance":
            current_mode = current_job.get("mode")
            return current_mode == "FULL" or current_mode == event.maintenance_mode
        if repository.busy or not repository.ready:
            return False
        try:
            accepted = repository.start_maintenance(event.maintenance_mode, request_id=event.request_id)
        except Exception as exc:
            self._fault("maintenance", "failed")
            self.logger.error(f"REPOSITORY FAILURE: cannot start scheduled maintenance: {exc}")
            return False
        if accepted:
            self.logger.info(tr(self, None, "scheduled"))
        return accepted

    def _dispatch_pending_maintenance(self) -> None:
        clock = self._clock
        repository = self._repository
        capture = self._capture
        if clock is None or repository is None or not repository.ready:
            return
        if repository.status.get("health", {}).get("status") == "FAILED":
            return
        if repository.busy or self._pending_capture or (capture is not None and capture.busy):
            return
        pending = clock.pending_maintenance
        if pending is None:
            return
        try:
            started = clock.dispatch_pending()
        except Exception as exc:
            self.logger.error(f"Scheduler failure while dispatching queued maintenance: {exc}")
            return
        if started is not None:
            self.logger.info(tr(self, None, "scheduled"))

    def _request_capture(self, *, scheduled_for: str | None) -> bool:
        config, capture, repository = self._runtime_config, self._capture, self._repository
        if config is None or not config.enabled or capture is None or repository is None or not repository.ready:
            return False
        if capture.busy or self._pending_capture:
            return False
        self._pending_capture = True
        self._capture_started = time.monotonic()
        self._pending_capture_scheduled_for = scheduled_for
        self._pending_capture_required_bytes = 0
        return True

    def _request_capture_space_recovery(self, required_bytes: int, scheduled_for: str | None) -> bool:
        config, capture, repository = self._runtime_config, self._capture, self._repository
        if config is None or not config.enabled or capture is None or repository is None or not repository.ready:
            return False
        if capture.busy or self._pending_capture or repository.busy:
            return False
        self._pending_capture = True
        self._pending_capture_scheduled_for = scheduled_for
        self._pending_capture_required_bytes = required_bytes
        return True

    def _handle_repository_result(self, result: dict[str, Any]) -> None:
        request_id = result.get("request_id")
        if isinstance(request_id, str) and self._clock is not None:
            self._clock.complete_pending(request_id)

        kind = result.get("kind")
        if kind == "restore":
            if self._restore_cancel_requested:
                self._repository.discard_restore()
                return
            try:
                self._repository.restore.arm(result["mutation"])
            except Exception as exc:
                self._repository.discard_restore()
                self._notify(self._recipient, "failed", error=exc)
            else:
                self._notify(self._recipient, "waiting")
            self._recipient = None
            return
        if kind == "discard":
            self._restoring = False
            self._notify(self._recipient, "restoreCancelled")
            self._recipient = None
            return
        if result.get("job") in ("restore", "discard") or result.get("cancelled_kind") == "restore":
            self._restoring = False
        if kind == "startup":
            repository = self._repository
            if repository.recovery_error:
                self.logger.warning(f"Could not update offline recovery tools: {repository.recovery_error}")
            report = repository.restore_result
            if report:
                key = report["key"]
                restored = saved = None
                if key == "restored":
                    restored = Catalog.resolve(repository.rows, report["snapshot"])
                    self._notify(None, key, id=label(restored))
                    if report["saved"]:
                        saved = Catalog.resolve(repository.rows, report["saved"])
                        self._notify(None, "originalSaved", id=label(saved))
                else:
                    self.logger.error(tr(self, None, key, error=report.get("error", "")))
                if self._alerts:
                    self._alerts.result(restored and restored["number"], saved and saved["number"])
            if repository is not None and repository.health.failed:
                self._fault("maintenance", "unhealthy")
                self.logger.critical(f"REPOSITORY FAILED: {repository.health.reason}; run /backup verify deep")
            return

        if kind == "refresh":
            snapshot = getattr(self._capture, "published", None)
            if snapshot:
                self._capture.published = None
                self._fault("capture")
                self._active = False
                row = Catalog.resolve(self._repository.rows, snapshot)
                self._notify(
                    self._capture_sender,
                    "captured",
                    id=label(row) + (" *" if row["pinned"] else ""),
                    seconds=f"{time.monotonic() - self._capture_started:.1f}",
                )
                self._capture_sender = None
            elif not self._pending_capture:
                if self._capture_sender is None:
                    self._fault("capture", "failed")
                self._notify(self._capture_sender, "captureFailed")
                self._capture_sender = None
            return
        if kind == "stats":
            data = result["mutation"]

            self._notify(self._recipient, "statsLine", **{k: format_size(v) for k, v in data.items()})
            self._notify(self._recipient, "total", total=format_size(sum(data.values())), path=self._storage_root)
            self._recipient = None
            return
        if kind == "error":
            if result.get("job") in ("maintenance", "startup", "verify"):
                self._fault("maintenance", "unhealthy" if self._repository.health.failed else "failed")
            elif result.get("job") in ("pre_capture", "refresh") and self._capture_sender is None:
                self._fault("capture", "failed")
            self._notify(self._recipient or self._capture_sender, "failed", error=result.get("error", ""))
            self._recipient = None
            if result.get("job") == "pre_capture" or not self._repository.ready:
                self._clear_pending_capture()
                self._capture_sender = None
            elif result.get("job") == "refresh":
                self._capture_sender = None
            return

        if kind == "cancelled":
            cancelled_kind = result.get("cancelled_kind", "repository")
            self._notify(self._capture_sender if cancelled_kind == "pre_capture" else self._recipient, "cancelled")
            self._recipient = None
            if cancelled_kind == "pre_capture":
                self._capture_sender = None
                self._clear_pending_capture()
            return

        if kind == "pre_capture":
            limits = result.get("raw_limits")
            if not isinstance(limits, dict):
                self.logger.error("REPOSITORY FAILURE: pre-capture job returned no result")
                self._clear_pending_capture()
                return

            logicalized = tuple(limits.get("logicalized") or ())
            dropped = tuple(limits.get("dropped") or ())
            if logicalized:
                self.logger.info(
                    f"Pre-capture logicalized {len(logicalized)} raw snapshot(s): {', '.join(logicalized)}"
                )
            if dropped:
                self.logger.critical(
                    f"CRITICAL RAW LIMIT: dropped oldest pending raw snapshot(s): {', '.join(dropped)}"
                )
            if limits.get("blocked_for_space"):
                self._fault("capture", "noSpace")
                self._notify(self._capture_sender, "noSpace")
                self._capture_sender = None
                self._clear_pending_capture()
                return

            capture = self._capture
            scheduled_for = self._pending_capture_scheduled_for
            self._clear_pending_capture()
            if capture is None or not capture.start_capture(scheduled_for=scheduled_for):
                self._fault("capture", "failed")
                self.logger.error("CAPTURE FAILURE: capture became unavailable after pre-capture checks")
            return

        if kind == "maintenance":
            maintenance = result.get("maintenance")
            if isinstance(maintenance, dict):
                self._fault("maintenance", "failed" if maintenance.get("failures") else None)
                self._log_maintenance(maintenance)
            return

        if kind == "mutation":
            action = result["mutation"]["operation"]
            key = {"rename": "renamed", "delete": "deleted"}.get(action, action + "Done")
            self._notify(self._recipient, key, id=self._mutation_label, count=len(self._repository.rows))
            self._recipient = None
        if kind == "export":
            destination = Path(result["export"]["destination"])
            if destination.is_relative_to(Path.cwd()):
                destination = destination.relative_to(Path.cwd())
            self._notify(self._recipient, "exported", path=destination.as_posix())
            self._recipient = None
        if kind == "verify":
            if (
                self._alerts
                and self._alerts.active.get("maintenance") == "unhealthy"
                and not self._repository.health.failed
            ):
                self._fault("maintenance")
            self._notify(self._recipient, "verified", count=result["verify"]["snapshots"])
            self._recipient = None

    def _notify(self, sender, key, **values):
        log = self.logger.error if key == "failed" else self.logger.info
        log(tr(self, None, key, **values))
        if sender is not None and hasattr(sender, "send_form") and sender in self.server.online_players:
            sender.send_message(tr(self, sender, key, **values))

    def _log_maintenance(self, result):
        counts = [
            ("compressedCount", len(result.get("committed") or ())),
            ("removedCount", len((result.get("retention") or {}).get("removed_snapshots", ()))),
        ]
        freed = (result.get("gc") or {}).get("removed_bytes", 0)

        def report(sender):
            parts = [tr(self, sender, key, count=n) for key, n in counts if n]
            if freed:
                parts.append(tr(self, sender, "reclaimed", size=format_size(freed)))
            return " · ".join(parts) or tr(self, sender, "completed")

        if any(n for _, n in counts) or freed or (self._recipient is not None and not result.get("failures")):
            self.logger.info(report(None))
            if self._recipient is not None and self._recipient in self.server.online_players:
                self._recipient.send_message(report(self._recipient))
        for failure in result.get("failures") or ():
            self._notify(self._recipient, "failed", error=failure["error"])
        self._recipient = None

    def _clear_pending_capture(self) -> None:
        self._pending_capture = False
        self._pending_capture_scheduled_for = None
        self._pending_capture_required_bytes = 0

    def _send_status(self, sender: CommandSender) -> None:
        config = self._runtime_config
        capture = self._capture
        repository = self._repository
        if config is None or capture is None or repository is None or self._storage_root is None:
            sender.send_error_message(tr(self, sender, "busy"))
            return

        sender.send_message(self.status_text(sender))

    def status_text(self, sender):
        repository = self._repository
        lines = [summary(self, sender)]
        if self._restoring:
            lines.append(tr(self, sender, "waiting" if repository.restore.pending else "preparing"))
        if self._freeze_lock or self._freeze_request is not None:
            lines.append(tr(self, sender, "frozen" if self._freeze_lock else "freezing"))
        pending = sum(r["type"] == "raw" for r in repository.rows)
        if pending:
            lines.append(tr(self, sender, "pending", count=pending))
        lines.append(tr(self, sender, "free", size=f"{shutil.disk_usage(self._storage_root).free / 1024**3:.2f}"))
        if repository.health.failed:
            lines.append(tr(self, sender, "unhealthy"))
        if self._capture.busy or self._pending_capture:
            lines.append(tr(self, sender, "start"))
        if repository.busy:
            lines.append(self._format_progress(repository.status["job"], self, sender))
        return "\n".join(lines)

    @staticmethod
    def _format_progress(job, plugin=None, sender=None):
        key = {"maintenance": "jobMaintenance", "export": "jobExport", "verify": "jobVerify", "stats": "jobStats"}.get(
            job.get("kind"), "jobOther"
        )
        if job.get("state") == "cancel_requested":
            key = "jobCancel"
        parts = [tr(plugin, sender, key)]
        if job.get("total") and job.get("current") is not None:
            percent = min(100, job["current"] * 100 / job["total"])
            parts.append(("~" if job.get("approximate") else "") + f"{percent:.1f}%")
        parts.append(EndKeepPlugin._format_elapsed(job.get("elapsed_seconds", 0)))
        return " · ".join(parts)

    @staticmethod
    def _format_elapsed(seconds: float) -> str:
        total = max(0, int(seconds))
        hours, remainder = divmod(total, 3600)
        minutes, secs = divmod(remainder, 60)
        if hours:
            return f"{hours:02d}:{minutes:02d}:{secs:02d}"
        return f"{minutes:02d}:{secs:02d}"

    def _command_list(self, sender, selector="1", page="1"):
        rows = self._repository.rows
        if selector in ("manual", "pinned"):
            rows = [r for r in rows if r[selector]]
        elif selector == "all":
            page = "1"
        elif selector.lstrip("-").isdigit():
            page = selector
        else:
            try:
                date = datetime.strptime(selector, "%Y-%m-%d").date()
            except ValueError:
                sender.send_error_message(tr(self, sender, "date"))
                return
            rows = [r for r in rows if datetime.fromisoformat(r["captured_at"]).astimezone().date() == date]
        if not rows:
            sender.send_message(tr(self, sender, "empty"))
            return
        size = len(rows) if selector == "all" else 10
        pages = (len(rows) + size - 1) // size
        if not page.isdecimal() or len(page) > 9 or not 1 <= int(page) <= pages:
            sender.send_error_message(tr(self, sender, "page", pages=pages))
            return
        start = (int(page) - 1) * size
        sender.send_message(tr(self, sender, "list", count=len(rows), page=page, pages=pages))
        for row in rows[::-1][start : start + size]:
            sender.send_message(line(row))

    def _command_maintenance(self, sender: CommandSender, *, full: bool) -> None:
        repository = self._repository
        capture = self._capture
        if repository is None or capture is None:
            sender.send_error_message(tr(self, sender, "busy"))
            return
        if capture.busy or self._pending_capture:
            sender.send_error_message(tr(self, sender, "busy"))
            return
        mode = "FULL" if full else "LOGIC_ONLY"
        try:
            accepted = repository.start_maintenance(mode)
        except Exception as exc:
            sender.send_error_message(tr(self, sender, "failed", error=exc))
            return
        if not accepted:
            sender.send_error_message(tr(self, sender, "busy"))
            return
        self._recipient = sender
        sender.send_message(tr(self, sender, "maintenance"))

    def _command_verify(self, sender: CommandSender, *, deep: bool) -> None:
        repository = self._repository
        capture = self._capture
        if repository is None or capture is None:
            sender.send_error_message(tr(self, sender, "busy"))
            return
        if capture.busy or self._pending_capture:
            sender.send_error_message(tr(self, sender, "busy"))
            return

        try:
            accepted = repository.start_verify(deep=deep)
        except Exception as exc:
            sender.send_error_message(tr(self, sender, "failed", error=exc))
            return
        if not accepted:
            sender.send_error_message(tr(self, sender, "busy"))
            return
        self._recipient = sender
        sender.send_message(tr(self, sender, "verify"))

    @staticmethod
    def _confirmation_sender_key(sender: CommandSender) -> str:
        # A new Python wrapper may be constructed for each invocation; use a
        # stable name rather than object identity. Include sender type to keep
        # console and player namespaces separate.
        return f"{type(sender).__name__}:{sender.name}"

    def _command_mutation(self, sender: CommandSender, operation: str, snapshot: str) -> None:
        repository = self._repository
        capture = self._capture
        if repository is None or capture is None:
            sender.send_error_message(tr(self, sender, "busy"))
            return
        if capture.busy or self._pending_capture:
            sender.send_error_message(tr(self, sender, "busy"))
            return

        key = self._confirmation_sender_key(sender)
        try:
            plan = repository.plan_mutation(operation, snapshot)
            self._pending_mutations[key] = PendingMutation(
                operation, snapshot, int(plan["generation"]), repository.revision
            )
        except Exception as exc:
            key = {
                "Cannot delete the only backup.": "onlyBackup",
                "cannot delete the only recovery point": "onlyCompressed",
                "All older backups are pinned.": "allPinned",
                "Compress the backup before rollover.": "compressFirst",
                "repository is busy or unavailable": "busy",
            }.get(str(exc), "failed")
            sender.send_error_message(tr(self, sender, key, error=exc))
            return

        if not self._runtime_config.require_confirmation:
            try:
                self._command_confirm(sender)
            finally:
                self._pending_mutations.pop(key, None)
            return
        title = label(Catalog.resolve(repository.rows, snapshot)) if operation != "renumber" else ""
        sender.send_message(
            tr(
                self,
                sender,
                "overwritePrompt"
                if operation == "restore" and not self._runtime_config.backup_before_restore
                else operation + "Prompt",
                id=title,
                count=len(repository.rows) if operation == "renumber" else len(plan["removed"]),
            )
        )

    def _command_confirm(self, sender: CommandSender) -> None:
        key = self._confirmation_sender_key(sender)
        preview = self._pending_mutations.get(key)
        if preview is None:
            sender.send_error_message(tr(self, sender, "none"))
            return

        repository = self._repository
        capture = self._capture
        if repository is None or capture is None:
            sender.send_error_message(tr(self, sender, "busy"))
            return

        try:
            current = repository.list_snapshots()["generation"]
        except Exception as exc:
            sender.send_error_message(tr(self, sender, "failed", error=exc))
            return
        if (current or 0) != preview.generation or preview.revision != repository.revision:
            self._pending_mutations.pop(key, None)
            sender.send_error_message(tr(self, sender, "stale"))
            return

        if capture.busy or self._pending_capture:
            sender.send_error_message(tr(self, sender, "busy"))
            return

        try:
            # The worker can finish deleting the selected row as soon as it is submitted.
            title = label(Catalog.resolve(repository.rows, preview.snapshot)) if preview.operation != "renumber" else ""
            if preview.operation == "restore":
                accepted = repository.start_restore(
                    preview.snapshot, self.server.level.name, self._runtime_config.backup_before_restore
                )
            elif preview.operation == "renumber":
                accepted = repository.edit("renumber", "all")
            else:
                accepted = repository.start_mutation(
                    preview.operation, preview.snapshot, expected_generation=preview.generation
                )
        except Exception as exc:
            sender.send_error_message(tr(self, sender, "failed", error=exc))
            return
        if not accepted:
            sender.send_error_message(tr(self, sender, "busy"))
            return

        self._pending_mutations.pop(key, None)
        self._recipient = sender
        self._mutation_label = title
        if preview.operation == "restore":
            self._restore_cancel_requested = False
            self._restoring = True
            self._pending_mutations.clear()
            sender.send_message(tr(self, sender, "preparing"))

    def _command_export(self, sender: CommandSender, snapshot: str, profile: str | None = None) -> None:
        repository = self._repository
        capture = self._capture
        if repository is None or capture is None:
            sender.send_error_message(tr(self, sender, "busy"))
            return
        if capture.busy or self._pending_capture:
            sender.send_error_message(tr(self, sender, "busy"))
            return
        try:
            accepted = repository.start_export(snapshot, profile)
        except Exception as exc:
            sender.send_error_message(tr(self, sender, "failed", error=exc))
            return
        if not accepted:
            sender.send_error_message(tr(self, sender, "busy"))
            return
        self._recipient = sender
        sender.send_message(tr(self, sender, "exporting", id=label(Catalog.resolve(repository.rows, snapshot))))

    def _command_cancel(self, sender: CommandSender) -> None:
        if getattr(self, "_restoring", False):
            self._recipient = sender
            if self._repository.restore.pending:
                self._repository.discard_restore()
            else:
                # Preparation can finish between the last worker checkpoint and the next tick.
                self._restore_cancel_requested = True
                self._repository.request_cancel()
                sender.send_message(tr(self, sender, "cancel"))
            return
        if getattr(self, "_freeze_request", None) is not None:
            self._freeze_request = None
            sender.send_message(tr(self, sender, "cancelled"))
            return
        if self._pending_mutations.pop(self._confirmation_sender_key(sender), None):
            sender.send_message(tr(self, sender, "confirmationCancelled"))
            return
        repository = self._repository
        if repository is None:
            sender.send_error_message(tr(self, sender, "busy"))
            return
        try:
            accepted = repository.request_cancel()
        except Exception as exc:
            sender.send_error_message(tr(self, sender, "failed", error=exc))
            return
        if not accepted:
            sender.send_error_message(tr(self, sender, "idle"))
            return
        sender.send_message(tr(self, sender, "cancel"))

    def _command_reload(self, sender: CommandSender) -> None:
        capture = self._capture
        repository = self._repository
        if (
            (capture is not None and capture.busy)
            or (repository is not None and repository.busy)
            or self._pending_capture
        ):
            sender.send_error_message(tr(self, sender, "busy"))
            return

        try:
            self._reconcile_and_reload_config()
            new_config = EndKeepConfig.from_mapping(self.config)
        except ConfigError as exc:
            sender.send_error_message(tr(self, sender, "failed", error=exc))
            return
        except Exception as exc:
            sender.send_error_message(tr(self, sender, "failed", error=exc))
            return

        self._close_runtime()
        try:
            self._configure_runtime(new_config)
        except Exception as exc:
            sender.send_error_message(tr(self, sender, "failed", error=exc))
            self.logger.critical(f"EndKeep runtime is unavailable after reload failure: {exc}")
            return
        sender.send_message(tr(self, sender, "reload"))
