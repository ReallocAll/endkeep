from __future__ import annotations

import json
from datetime import datetime

from endstone.form import ActionForm, Button, ModalForm, TextInput, Toggle

from .messages import tr


def label(row):
    name = row.get("name", "")
    return f"#{row['number']}" + (f' "{name}"' if name else "")


def line(row):
    when = datetime.fromisoformat(row["captured_at"]).astimezone()
    return f"#{row['number']}  {when:%Y-%m-%d %H:%M}  {'* ' if row['pinned'] else ''}{row['name']}".rstrip()


def details(plugin, sender, row):
    def t(key, **v):
        return tr(plugin, sender, key, **v)

    creator = row["creator"] or t("unknown" if row["manual"] else "automatic")
    return "\n".join(
        [
            line(row),
            t("detail", world=row["world_name"], creator=creator),
            t("fixed" if row["pinned"] else "normal"),
            t("raw" if row["type"] == "raw" else "compressed"),
        ]
    )


def menu(plugin, player, screen="main", page=0, selected=None, selector=None):
    repo = plugin._repository

    def t(key, **v):
        return tr(plugin, player, key, **v)

    if repo is None or not repo.ready:
        player.send_error_message(t("busy"))
        return
    rows = repo.rows

    def valid(p):
        return plugin._repository is repo and p.has_permission("endkeep.admin")

    def go(p, view="main", index=0, key=None, fixed=None):
        if valid(p):
            menu(plugin, p, view, index, key, fixed)

    def send(p, args):
        if valid(p):
            plugin.dispatch_backup(p, args)

    if screen == "date":

        def search(p, data):
            if not valid(p):
                return
            value = json.loads(data)[0].strip()
            try:
                day = datetime.strptime(value, "%Y-%m-%d").date()
            except ValueError:
                p.send_error_message(t("date"))
                return
            go(p, "browse", fixed=day)

        player.send_form(ModalForm(t("byDate"), [TextInput(t("byDate"), "YYYY-MM-DD")], on_submit=search))
        return
    if screen in ("create", "rename"):
        controls = [TextInput(t("name"), "", selected["name"] if selected else "")]
        if screen == "create":
            controls.append(Toggle(t("pin"), plugin._runtime_config.capture.pin_manual))

        def submit(p, data):
            if not valid(p):
                return
            values = json.loads(data)
            if screen == "create":
                plugin.create_backup(p, values[0], values[1])
            else:
                send(p, ["rename", selected["snapshot"], values[0]])

        player.send_form(ModalForm(t(screen), controls, on_submit=submit))
        return
    choices = []
    content = ""
    if screen == "main":
        content = summary(plugin, player)
        choices = [
            (t("create"), lambda p: go(p, "create")),
            (t("browse"), lambda p: go(p, "browse")),
            (t("pinned"), lambda p: go(p, "browse", fixed="pinned")),
            (t("stats"), lambda p: send(p, ["stats"])),
            (t("status"), lambda p: go(p, "status")),
            (t("manual"), lambda p: go(p, "browse", fixed="manual")),
            (t("byDate"), lambda p: go(p, "date")),
            (t("advanced"), lambda p: go(p, "advanced")),
        ]
    elif screen == "advanced":
        choices = [
            (t("compress"), lambda p: send(p, ["maintenance"])),
            (t("cleanup"), lambda p: send(p, ["maintenance", "full"])),
            (t("check"), lambda p: send(p, ["verify"])),
            (t("deep"), lambda p: send(p, ["verify", "deep"])),
            (t("back"), go),
        ]
    elif screen == "status":
        content = plugin.status_text(player)
        job = repo.status["job"]
        choices = [(t("refresh"), lambda p: go(p, "status"))]
        if job["cancelable"] and repo.busy:
            current = repo._future

            def cancel(p):
                if current is repo._future:
                    send(p, ["cancel"])
                else:
                    go(p, "status")

            choices.append((t("stop"), cancel))
        choices.append((t("back"), go))
    elif screen == "profile":
        content = label(selected)
        choices = [
            (t(profile), lambda p, mode=profile: send(p, ["export", selected["snapshot"], mode]))
            for profile in ("fast", "balanced", "compact")
        ]
        choices.append((t("back"), lambda p: go(p, "detail", page, selected, selector)))
    elif screen == "browse":
        items = [r for r in reversed(rows) if matches(r, selector)]
        page = min(page, max(0, (len(items) - 1) // 10))
        content = t("empty") if not items else t("list", count=len(items), page=page + 1, pages=(len(items) + 9) // 10)
        for row in items[page * 10 : page * 10 + 10]:
            choices.append((line(row), lambda p, r=row: go(p, "detail", page, r, selector)))
        if page:
            choices.append((t("prev"), lambda p: go(p, "browse", page - 1, fixed=selector)))
        if len(items) > 10 * (page + 1):
            choices.append((t("next"), lambda p: go(p, "browse", page + 1, fixed=selector)))
        choices.append((t("back"), go))
    else:
        key = selected["snapshot"]
        if selected not in rows:
            player.send_error_message(t("stale"))
            return
        content = details(plugin, player, selected)
        action = "unpin" if selected["pinned"] else "pin"

        def change(p, operation):
            if selected not in repo.rows:
                p.send_error_message(t("stale"))
                return
            sender_key = plugin._confirmation_sender_key(p)
            previous = plugin._pending_mutations.get(sender_key)
            send(p, [operation, key])
            token = plugin._pending_mutations.get(sender_key)
            if token and token is not previous:

                def commit(who):
                    if valid(who) and plugin._pending_mutations.get(plugin._confirmation_sender_key(who)) is token:
                        send(who, ["confirm"])

                def abort(who):
                    sender_key = plugin._confirmation_sender_key(who)
                    if plugin._pending_mutations.get(sender_key) is token:
                        plugin._pending_mutations.pop(sender_key)

                p.send_form(
                    ActionForm(
                        t(operation),
                        t(
                            "overwritePrompt"
                            if operation == "restore" and not plugin._runtime_config.backup_before_restore
                            else operation + "Prompt",
                            id=label(selected),
                        ),
                        [Button(t("back")), Button(t("confirm"))],
                        on_submit=lambda who, i: commit(who) if i == 1 else abort(who),
                        on_close=abort,
                    )
                )

        choices = [
            (
                t("export"),
                lambda p: (
                    send(p, ["export", key])
                    if selected["type"] == "raw"
                    else go(p, "profile", page, selected, selector)
                ),
            ),
            (t("rename"), lambda p: go(p, "rename", page, selected)),
            (t(action), lambda p: send(p, [action, key])),
            (t("restore"), lambda p: change(p, "restore")),
            (t("delete"), lambda p: change(p, "delete")),
            (t("back"), lambda p: go(p, "browse", page, fixed=selector)),
        ]

    if screen == "main" and plugin._restoring:
        current = repo.restore.pending or repo._future

        def cancel_restore(p):
            if plugin._restoring and current is (repo.restore.pending or repo._future):
                send(p, ["cancel"])
            else:
                p.send_error_message(t("stale"))

        choices.insert(0, (t("cancelRestore"), cancel_restore))

    def choose(p, i):
        if valid(p) and 0 <= i < len(choices):
            choices[i][1](p)

    player.send_form(ActionForm("EndKeep", content, [Button(x) for x, _ in choices], on_submit=choose))


def matches(row, selector):
    if selector is None:
        return True
    if isinstance(selector, str):
        return row[selector]
    return datetime.fromisoformat(row["captured_at"]).astimezone().date() == selector


def summary(plugin, sender):
    rows = plugin._repository.rows
    config = plugin._runtime_config

    def t(key, **v):
        return tr(plugin, sender, key, **v)

    lines = [t("count", count=len(rows), pins=sum(r["pinned"] for r in rows))]
    if rows:
        lines.append(
            t("last", time=datetime.fromisoformat(rows[-1]["captured_at"]).astimezone().strftime("%Y-%m-%d %H:%M"))
        )
    now = datetime.now().strftime("%H:%M")

    def upcoming(times):
        return min((s for s in times if s > now), default=min(times))

    lines.append(
        t("schedule", capture=upcoming(config.capture.times), maintenance=upcoming(config.maintenance.times))
        if config.enabled
        else t("off")
    )
    return "\n".join(lines)
