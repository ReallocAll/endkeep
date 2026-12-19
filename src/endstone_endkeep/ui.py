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


def menu(plugin, player, screen="main", page=0, selected=None, pinned=False):
    repo = plugin._repository

    def t(key, **v):
        return tr(plugin, player, key, **v)

    if repo is None or not repo.ready:
        player.send_error_message(t("busy"))
        return
    rows = repo.rows

    def valid(p):
        return plugin._repository is repo and p.has_permission("endkeep.admin")

    def go(p, view="main", index=0, key=None, fixed=False):
        if valid(p):
            menu(plugin, p, view, index, key, fixed)

    def send(p, args):
        if valid(p):
            plugin.dispatch_backup(p, args)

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
            (t("pinned"), lambda p: go(p, "browse", fixed=True)),
            (t("stats"), lambda p: send(p, ["stats"])),
            (t("status"), lambda p: send(p, ["status"])),
        ]
    elif screen == "browse":
        items = [r for r in reversed(rows) if not pinned or r["pinned"]]
        content = t("empty") if not items else t("list", count=len(items), page=page + 1, pages=(len(items) + 9) // 10)
        for row in items[page * 10 : page * 10 + 10]:
            choices.append((line(row), lambda p, r=row: go(p, "detail", page, r, pinned)))
        if page:
            choices.append((t("prev"), lambda p: go(p, "browse", page - 1, fixed=pinned)))
        if len(items) > 10 * (page + 1):
            choices.append((t("next"), lambda p: go(p, "browse", page + 1, fixed=pinned)))
        choices.append((t("back"), go))
    else:
        key = selected["snapshot"]
        if selected not in rows:
            player.send_error_message(t("stale"))
            return
        content = details(plugin, player, selected)
        action = "unpin" if selected["pinned"] else "pin"

        def remove(p):
            if selected not in repo.rows:
                p.send_error_message(t("stale"))
                return
            sender_key = plugin._confirmation_sender_key(p)
            previous = plugin._pending_mutations.get(sender_key)
            send(p, ["delete", key])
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
                        t("delete"),
                        label(selected),
                        [Button(t("back")), Button(t("confirm"))],
                        on_submit=lambda who, i: commit(who) if i == 1 else abort(who),
                        on_close=abort,
                    )
                )

        choices = [
            (t("export"), lambda p: send(p, ["export", key])),
            (t("rename"), lambda p: go(p, "rename", page, selected)),
            (t(action), lambda p: send(p, [action, key])),
            (t("delete"), remove),
            (t("back"), lambda p: go(p, "browse", page, fixed=pinned)),
        ]

    def choose(p, i):
        if valid(p) and 0 <= i < len(choices):
            choices[i][1](p)

    player.send_form(ActionForm("EndKeep", content, [Button(x) for x, _ in choices], on_submit=choose))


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
