from __future__ import annotations

from types import SimpleNamespace

import pytest

from endstone_endkeep.plugin import EndKeepPlugin
from tests.test_confirmation import Sender


class ListHarness:
    on_command = EndKeepPlugin.on_command
    _command_list = EndKeepPlugin._command_list

    def __init__(self, count: int) -> None:
        self.snapshots = [
            {
                "snapshot": f"20261006-12{i:02d}00",
                "type": "base" if i == 0 else "delta",
                "captured_at": "2026-10-06T12:00:00+08:00",
                "records": i,
                "state_sha256": "a" * 64,
            }
            for i in range(count)
        ]
        self._repository = SimpleNamespace(list_snapshots=lambda: {"generation": 7, "snapshots": self.snapshots})


@pytest.mark.parametrize(
    ("args", "indices"),
    [
        (["list"], list(range(23))),
        (["list", "1"], list(range(22, 12, -1))),
        (["list", "2"], list(range(12, 2, -1))),
        (["list", "3"], [2, 1, 0]),
    ],
)
def test_list_pages_preserve_all_snapshots(args: list[str], indices: list[int]) -> None:
    harness = ListHarness(23)
    sender = Sender("admin")
    assert harness.on_command(sender, SimpleNamespace(name="backup"), args)
    assert not sender.errors
    assert sender.messages[0].startswith("EndKeep repository generation 7: 23 snapshot(s)")
    if len(args) == 2:
        assert sender.messages[0].endswith(f"(page {args[1]}/3)")
    else:
        assert "page" not in sender.messages[0]
    assert [row.split()[0] for row in sender.messages[1:]] == [harness.snapshots[i]["snapshot"] for i in indices]
    assert len(harness.snapshots) == 23


@pytest.mark.parametrize("page", ["0", "-1", "abc", "4"])
def test_list_rejects_invalid_pages(page: str) -> None:
    harness = ListHarness(23)
    sender = Sender("admin")
    assert harness.on_command(sender, SimpleNamespace(name="backup"), ["list", page])
    assert sender.errors
    assert not sender.messages


def test_list_empty_and_extra_arguments() -> None:
    harness = ListHarness(0)
    sender = Sender("admin")
    assert harness.on_command(sender, SimpleNamespace(name="backup"), ["list", "1"])
    assert sender.messages == ["EndKeep repository is empty."]
    assert not harness.on_command(sender, SimpleNamespace(name="backup"), ["list", "1", "2"])
