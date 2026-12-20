from types import SimpleNamespace

import pytest

from endstone_endkeep.plugin import EndKeepPlugin
from endstone_endkeep.repository.lock import RepositoryLock, RepositoryLockError


def test_freeze_drains_and_excludes_writers(tmp_path):
    messages = []
    sender = SimpleNamespace(send_message=messages.append, send_error_message=messages.append)
    repo = SimpleNamespace(ready=True, busy=True, repo_root=tmp_path)

    class Harness:
        _repository = repo
        _freeze_lock = _freeze_request = None
        _pending_capture = False
        _capture = SimpleNamespace(busy=True)
        _try_freeze = EndKeepPlugin._try_freeze
        _release_freeze = EndKeepPlugin._release_freeze
        _command_cancel = EndKeepPlugin._command_cancel

        def _notify(self, sender, key):
            messages.append(key)

    h = Harness()

    def run(action):
        EndKeepPlugin.dispatch_backup(h, sender, [action])

    run("freeze")
    assert "Waiting" in messages[-1]
    run("cancel")
    assert h._freeze_request is None
    run("freeze")
    repo.busy = False
    assert not h._try_freeze()
    h._capture.busy = False
    assert h._try_freeze()
    with pytest.raises(RepositoryLockError), RepositoryLock(tmp_path):
        pass
    for action in ("create", "reload", "confirm", "maintenance"):
        run(action)
        assert "frozen" in messages[-1]
    run("unfreeze")
    with RepositoryLock(tmp_path):
        assert h._freeze_lock is None
