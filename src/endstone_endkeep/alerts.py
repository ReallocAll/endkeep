"""Deliver a fault once per administrator until the corresponding task succeeds."""

import json

from .messages import tr


class Alerts:
    def __init__(self, plugin, path):
        self.plugin = plugin
        self.path = path
        self.seen = {}
        self.report = None
        self.active = {}
        try:
            if path.exists():
                self.active = json.loads(path.read_text("utf-8"))
                if not isinstance(self.active, dict):
                    self.active = {}
                self.active = {
                    k: v
                    for k, v in self.active.items()
                    if k in ("maintenance", "capture") and v in ("failed", "busy", "unhealthy", "noSpace")
                }
        except (ValueError, OSError) as exc:
            plugin.logger.warning(str(exc))

    def set(self, task, reason=None):
        if self.active.get(task) == reason:
            return
        if reason:
            self.active[task] = reason
            self.seen[task] = set()
        else:
            self.active.pop(task, None)
            self.seen.pop(task, None)
        try:
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.active), "utf-8")
            tmp.replace(self.path)
        except OSError as exc:
            self.plugin.logger.warning(str(exc))
        if not reason:
            self.broadcast(task + "Recovered")
        self.deliver()

    def admins(self):
        for player in self.plugin.server.online_players:
            if player.has_permission("endkeep.admin"):
                yield player

    def broadcast(self, key, **values):
        for player in self.admins():
            player.send_message(tr(self.plugin, player, key, **values))

    def result(self, key):
        self.report = key
        self.deliver()

    def deliver(self):
        if self.report:
            recipients = list(self.admins())
            if recipients:
                for player in recipients:
                    player.send_message(
                        tr(self.plugin, player, "restoreSuccess" if self.report == "restored" else "restoreIssue")
                    )
                self.report = None
        if self.active:
            for player in self.admins():
                for task, reason in self.active.items():
                    seen = self.seen.setdefault(task, set())
                    if player.name not in seen:
                        player.send_message(
                            tr(self.plugin, player, task + "Alert", error=tr(self.plugin, player, "reason_" + reason))
                        )
                        seen.add(player.name)
