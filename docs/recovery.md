# Recovery

- **Server running?** [Export a recovery point](#export-from-a-running-server) while players stay online.
- **Server won't start?** [Restore without Endstone](#restore-without-endstone) using a copy of your backups.
- **Latest capture missing from the list?** Check for [pending snapshots](#pending-snapshots).

Both export and restore create a separate world folder. **Stop the server
before [switching worlds](#resume-backups).** Keep the original world and
an independent copy of the backups until you've checked the restored world.

## Copy your backups

Wait for active jobs to finish, stop Endstone and any offline tools, then copy
the whole [backup folder](configuration.md#disk-space) (`backups/` by default)
to another machine. Include both `repo/` and `raw/`. Save the matching offline
bundle with the copy.

If the server must stay online, take a consistent filesystem snapshot covering
the entire backup folder and copy from that snapshot. A file-by-file copy of a
live repository can mix files from different revisions during maintenance.

## Export from a running server

1. Find the recovery point in `/backup list` and check its capture time. Wait
   until capture and repository work are idle in `/backup status`.
2. Run `/backup export <id>`, replacing `<id>` with the ID from the list.
3. Check progress with `/backup status`. Wait for `Repository export complete`
   in the server log before using the folder.

The log shows the destination, normally `backups/exports/<id>/`. EndKeep won't
overwrite an existing export. Move a previous export elsewhere before repeating
the same export.

## Restore without Endstone

Download `endkeep-offline-<platform>.zip` for the recovery machine from the
[release](https://github.com/ReallocAll/endkeep/releases) that created the backups.
Extract it and open a terminal in the folder containing `endkeep-offline.py`.
Keep the bundled executable beside the script. The release bundles support
Windows x86-64 and Linux x86-64 (glibc 2.34 or later). You'll need Python 3.12–3.15
and the packages in `requirements-offline.txt`. BDS and Endstone aren't required.

Use a working copy of the backups. Point `--repo` at its **`repo/` subfolder**.
Run the commands one at a time. Choose an ID from `list`, wait for `verify` to
print `PASS`, then replace `SNAPSHOT_ID` with that ID. The restore destination
**must not already exist**. Omit `--snapshot SNAPSHOT_ID` for the latest
committed recovery point.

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

Use an installed Python 3.12–3.15 interpreter. Check `python --version` first.
If you use the Windows Python launcher, you can replace `python` with `py -3.14`
(or another supported version).

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-offline.txt

$repo = "D:\backup-copy\repo"
.\.venv\Scripts\python.exe endkeep-offline.py --repo $repo list
.\.venv\Scripts\python.exe endkeep-offline.py --repo $repo verify
.\.venv\Scripts\python.exe endkeep-offline.py --repo $repo restore "D:\restored-world" --snapshot SNAPSHOT_ID
```

After `RESTORED`, [check the world](#resume-backups) before opening it to players.
If verification fails, keep the error output and try another independent copy.

### Restore profiles

Both methods support three compression profiles for the restored world.
They verify the same world data. For example, use `/backup export <id> compact`
or add `--profile compact` to the offline restore command.

| Profile | When to use it |
| --- | --- |
| `fast` (default) | Restore quickly when you have room for a larger world. |
| `balanced` | Trade some restore speed for a smaller world. |
| `compact` | Favor a smaller world when restore time matters less. |

## Pending snapshots

If the server stopped between capture and maintenance, the newest snapshot may
still be in `raw/<id>/`. The offline tool only reads committed recovery points.
If the original server is running, run [manual maintenance](using-endkeep.md#reading-backup-status)
and check `/backup list` again.

Look for both `snapshot.json` and the world folder inside `raw/<id>/`.
Leave `raw/.incoming/` alone; it can contain incomplete captures. To recover a
complete pending snapshot, work on a copy in an isolated Endstone instance.

1. Install the same EndKeep release on a test server with a disposable world.
   Stop it after it creates its configuration.
2. In the test server's `plugins/endkeep/config.toml`, set `enabled = false` at
   the top and `path = "recovery-copy"` under `[storage]`. Use a new, empty folder.
3. Copy the entire `raw/<id>/` directory to `recovery-copy/raw/<id>/` in the test
   server's working directory. Keep the ID and all filenames unchanged.
4. Start the test server. Check `/backup status` for `raw_pending=1` and an idle
   repository. Run `/backup maintenance` and wait for `failures=0`.
5. Confirm the ID with `/backup list`. Run `/backup verify deep`, wait for
   `Repository deep verify PASS`, then [export the world](#export-from-a-running-server).

If processing fails, preserve the original snapshot and logs. Try an earlier
committed recovery point while you investigate.

## Resume backups

Test a copy of the recovered world on a separate server first. Check a familiar
build, a player's inventory or a scoreboard against what you expect at that
capture time. Integrity checks alone can't tell you which changes BDS had saved.

1. Stop the live server. Move the original world folder somewhere safe outside
   `worlds/`. Never merge old and restored world files.
2. Copy the restored world into `worlds/`. Match the folder name to `level-name`
   in `server.properties`, including capitalization.
   - **Same name** (for example, `worlds/Survival/` and `level-name=Survival`).
     Keep the existing `storage.path` to continue the same backup history.
   - **New name**. Set `storage.path` to a **new, empty folder**. EndKeep won't
     add a differently named world to the old repository.
3. Start the server, check the world and [take a new backup](../README.md#quick-start).
   Confirm that its ID appears in `/backup list`.

## Offline management

The standalone tool also supports `delete` and `rollover` with confirmation.
Stop Endstone and other tools using the repository, then make an independent copy.
Use `--help` for options. Installing the plugin wheel with pip also provides
the `endkeep` command. Placing the wheel in `plugins/` alone doesn't install
that command in your shell.
