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
