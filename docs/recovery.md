# Recovery

- [Export online](#export-from-a-running-server) if the server is running.
- [Restore offline](#restore-without-endstone) if Endstone won't start.
- [Recover a pending snapshot](#pending-snapshots) if capture finished but maintenance did not.

Both restore methods create a separate world. **Stop the server before
[switching worlds](#resume-backups).** Keep the original until recovery is confirmed.

## Copy your backups

Wait for active jobs to finish, stop Endstone and any offline tools, then
copy the entire backup folder (`backups/` by default) off-server, including
`repo/` and `raw/`. Keep the matching offline bundle.

For an online copy, use a consistent filesystem snapshot of the whole backup
folder. Copying live files individually can mix repository revisions.

## Export from a running server

1. Choose an ID from `/backup list` and wait for `capture=idle` and `repository=idle` in `/backup status`.
2. Run `/backup export <id>`.
3. Wait for `Repository export complete` in the server log.

The log gives the output path, normally `backups/exports/<id>/`.
Move any existing export before repeating the command.

## Restore without Endstone

Download `endkeep-offline-<platform>.zip` from the [release](https://github.com/ReallocAll/endkeep/releases)
that created your backups. Extract it and open a terminal in the folder
containing `endkeep-offline.py` and the bundled executable.

Requires Python 3.12–3.15 and the same [platform support](../README.md#installation)
as the plugin. BDS and Endstone are not needed.

Use a copy of your backups. Set the repository path to its `repo/` subfolder.
Run `list`, then `verify` and wait for `PASS`. Replace `SNAPSHOT_ID` with the
chosen ID. The output directory must not exist. Omit `--snapshot SNAPSHOT_ID`
to restore the latest recovery point.

### Linux

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-offline.txt
chmod +x endkeep-replay

REPO="/srv/backup-copy/repo"
.venv/bin/python endkeep-offline.py --repo "$REPO" list
.venv/bin/python endkeep-offline.py --repo "$REPO" verify
.venv/bin/python endkeep-offline.py --repo "$REPO" restore ./restored-world --snapshot SNAPSHOT_ID
```

### Windows (PowerShell)

Use a supported `python` interpreter, or replace it with `py -3.14` if the
Python launcher is installed.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-offline.txt

$repo = "D:\backup-copy\repo"
.\.venv\Scripts\python.exe endkeep-offline.py --repo $repo list
.\.venv\Scripts\python.exe endkeep-offline.py --repo $repo verify
.\.venv\Scripts\python.exe endkeep-offline.py --repo $repo restore "D:\restored-world" --snapshot SNAPSHOT_ID
```

After `RESTORED`, [test the world](#resume-backups). If verification fails,
save the error output and try another copy.

### Restore profiles

Use `/backup export <id> compact` or add `--profile compact` to offline restore.
All profiles restore and verify the same logical world data.

| Profile | Tradeoff |
| --- | --- |
| `fast` (default) | Faster restore, larger world. |
| `balanced` | Balance speed and size. |
| `compact` | Smaller world, slower restore. |

## Pending snapshots

The offline tool reads committed points only. If the server is running,
try `/backup maintenance` and check `/backup list`.

Otherwise, look for a complete `raw/<id>/` directory containing `snapshot.json`
and the world folder. Do not use `raw/.incoming/`, which may contain incomplete captures.

1. Install the same EndKeep version on a disposable test server. Start it to
   create the config, then stop it.
2. In `plugins/endkeep/config.toml`, set `enabled = false` at the top and
   `path = "recovery-copy"` under `[storage]`. Use a new, empty backup folder.
3. Copy the complete directory to `recovery-copy/raw/<id>/` without renaming files.
4. Start the test server. Wait for an idle repository and `raw_pending=1`.
   Run `/backup maintenance`; check `failures=0` and the ID in `/backup list`.
5. Run `/backup verify deep`, wait for `Repository deep verify PASS` and [export](#export-from-a-running-server).

If processing fails, keep the source and logs; try an earlier committed point.

## Resume backups

Test a copy on a separate BDS instance before opening it to players. Check
expected game state (builds, inventory or scores), not just file integrity.

1. Stop the live server and move the original world outside `worlds/`.
   Never merge old and restored files.
2. Copy the restored world into `worlds/`, matching `level-name` in
   `server.properties` exactly.
   - Same world name: keep `storage.path` to continue the history.
   - New world name: use a new, empty `storage.path`.
3. Start the server, check the world and [take a new backup](../README.md#quick-start).
   Confirm it appears in `/backup list`.

## Offline management

The standalone tool also supports `delete` and `rollover` with confirmation.
Stop other repository users and [copy your backups](#copy-your-backups) first.
See `--help`. Installing the wheel with pip also provides the `endkeep` CLI;
placing it in `plugins/` alone does not.
