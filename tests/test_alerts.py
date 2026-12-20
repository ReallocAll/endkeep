from types import SimpleNamespace

from endstone_endkeep.alerts import Alerts


def test_alerts_survive_restart_and_respect_permission(tmp_path):
    messages = []
    server = SimpleNamespace(online_players=[])
    plugin = SimpleNamespace(server=server)
    path = tmp_path / "alerts.json"
    Alerts(plugin, path).set("capture", "noSpace")
    alerts = Alerts(plugin, path)
    server.online_players = [
        SimpleNamespace(name="player", has_permission=lambda _: False, send_message=messages.append),
        SimpleNamespace(name="admin", has_permission=lambda p: p == "endkeep.admin", send_message=messages.append),
    ]
    alerts.deliver()
    alerts.set("capture", "noSpace")
    alerts.deliver()
    assert len(messages) == 1 and "disk space" in messages[0]
    alerts.set("capture")
    assert len(messages) == 2 and not Alerts(plugin, path).active


def test_muted_capture_recovery_clears_old_fault(tmp_path):
    messages = []
    admin = SimpleNamespace(name="admin", has_permission=lambda _: True, send_message=messages.append)
    server = SimpleNamespace(online_players=[])
    plugin = SimpleNamespace(server=server)
    path = tmp_path / "alerts.json"
    Alerts(plugin, path).set("capture", "failed")
    server.online_players.append(admin)
    muted = Alerts(plugin, path, enabled=False)
    muted.set("capture")
    muted.deliver()
    Alerts(plugin, path).deliver()
    assert not messages
    muted.set("maintenance", "unhealthy")
    assert not messages
    Alerts(plugin, path).deliver()
    assert len(messages) == 1 and "Maintenance" in messages[0]


def test_restore_reports_survive_reload_until_admin_receives_them(tmp_path):
    from endstone_endkeep.messages import Messages

    messages = []
    player = SimpleNamespace(name="player", has_permission=lambda _: False, send_message=messages.append)
    server = SimpleNamespace(online_players=[player])
    plugin = SimpleNamespace(server=server, messages=Messages(tmp_path / "languages"))
    path = tmp_path / "alerts.json"
    alerts = Alerts(plugin, path)
    alerts.set("capture", "failed")
    alerts.result(42, 58)
    alerts.result(9)
    alerts.result()
    alerts.set("capture")
    assert not messages
    server.online_players.append(
        SimpleNamespace(name="op", locale="zh_CN", has_permission=lambda _: True, send_message=messages.append)
    )
    Alerts(plugin, path, enabled=False).deliver()
    assert not messages
    Alerts(plugin, path).deliver()
    Alerts(plugin, path).deliver()
    assert messages == [
        "[EndKeep] 已恢复至备份 #42，原存档已保存为备份 #58。",
        "[EndKeep] 已恢复至备份 #9。",
        "[EndKeep] 回档遇到问题，请查看服务器日志。",
    ]
