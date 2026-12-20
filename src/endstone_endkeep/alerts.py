"""Deliver a fault once per administrator until the corresponding task succeeds."""

import json

from .messages import tr


class Alerts:
    def __init__(self, plugin, path, *, enabled=True):
        self.plugin = plugin
        self.path = path
        self.seen = {}
        self.enabled = enabled
        self.reports = []
        self.active = {}
        try:
            if path.exists():
                self.active = json.loads(path.read_text("utf-8"))
                if not isinstance(self.active, dict):
                    self.active = {}
                reports = self.active.get("restores")
                if isinstance(reports, list):
                    self.reports = [
                        pair
                        for pair in reports
                        if isinstance(pair, list) and len(pair) == 2 and all(n is None or type(n) is int for n in pair)
                    ]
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
        self.save()
        if not reason and self.enabled:
            self.broadcast(task + "Recovered")
        self.deliver()

    def save(self):
        state = dict(self.active)
        if self.reports:
            state["restores"] = self.reports
        try:
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(state), "utf-8")
            tmp.replace(self.path)
        except OSError as exc:
            self.plugin.logger.warning(str(exc))

    def admins(self):
        for player in self.plugin.server.online_players:
            if player.has_permission("endkeep.admin"):
                yield player

    def broadcast(self, key, **values):
        for player in self.admins():
            player.send_message(tr(self.plugin, player, key, **values))

    def result(self, restored=None, saved=None):
        if self.enabled:
            self.reports.append([restored, saved])
            self.save()
            self.deliver()

    def deliver(self):
        if not self.enabled:
            return
        if self.reports:
            recipients = list(self.admins())
            if not recipients:
                return
            for restored, saved in self.reports:
                for player in recipients:
                    if restored is None:
                        message = tr(self.plugin, player, "restoreIssue")
                    elif saved is None:
                        message = tr(self.plugin, player, "restoreNumber", id=restored)
                    else:
                        message = tr(self.plugin, player, "restoreNumbers", id=restored, saved=saved)
                    player.send_message(message)
            self.reports.clear()
            self.save()
        if self.active:
            for player in self.admins():
                for task, reason in self.active.items():
                    seen = self.seen.setdefault(task, set())
                    if player.name not in seen:
                        player.send_message(
                            tr(self.plugin, player, task + "Alert", error=tr(self.plugin, player, "reason_" + reason))
                        )
                        seen.add(player.name)
