# Recovery

- [Export online](#export-from-a-running-server) if the server is running.
- [Restore offline](#restore-without-endstone) if Endstone won't start.
- [Restore an uncompressed backup](#uncompressed-backups) if capture finished but maintenance did not.

Both restore methods create a separate world. **Stop the server before
[switching worlds](#resume-backups).** Keep the original until recovery is confirmed.

Online backups capture the files Bedrock makes available. A command can
succeed before its effects reach those files. For example, a restored
scoreboard may show an earlier score. If a specific change must be present,
check an exported copy on a separate server before replacing the original.
Compression and deep verification cannot add changes that were still in memory.

## Copy your backups

Wait for active jobs to finish, stop Endstone and any offline tools, then
copy the entire backup folder (`backups/` by default) off-server, including
`repo/` and `raw/`. Keep the matching offline bundle.

For an online copy, use a consistent filesystem snapshot of the whole backup
folder. Copying live files individually can mix repository revisions.

## Export from a running server

Run `/backup list`, then `/backup export 7` to export backup 7. The command
prints the destination, normally `worlds/EndKeep-7/`. Repeated exports get a numeric
suffix. Export never changes the active world.

## Restore without Endstone

Extract `endkeep-offline.zip` from the [matching release](https://github.com/ReallocAll/endkeep/releases)
and keep `bin/` beside `endkeep.py`. Use Python 3.9 or newer on Windows or Linux x86-64.
Stop Endstone or work on a separate copy. Run `python endkeep.py` and select
the backup folder if prompted. Press Enter to select the latest backup, then
Enter again to restore into a new `restored-<number>` folder. Use L for the
full list, O to change folders or V to verify compressed backups.
With Python 3.9 or 3.10, select custom storage folders manually. For scripts,
pass the path to the `repo/` subfolder explicitly. Run the examples below
from the directory containing `endkeep.py` and `backups/`. Replace `7` with
the number from `list`, or omit `--snapshot 7` to restore the latest backup.

### Linux

For scripted recovery:

```sh
python3 endkeep.py --repo backups/repo list
python3 endkeep.py --repo backups/repo restore restored-world --snapshot 7
```

### Windows (PowerShell)

```powershell
python endkeep.py --repo backups/repo list
python endkeep.py --repo backups/repo restore restored-world --snapshot 7
```

### Restore profiles

Use `/backup export <id> compact` or add `--profile compact` to offline restore.
All profiles restore and verify the same logical world data.

| Profile | Tradeoff |
| --- | --- |
| `fast` (default) | Faster restore, larger world. |
| `balanced` | Balance speed and size. |
| `compact` | Smaller world, slower restore. |

## Uncompressed backups

Complete uncompressed backups appear in the same list and can be restored
directly. Profiles only affect compressed backups. Keep the whole `raw/`
directory with `repo/`. Never use incomplete files in `raw/.incoming/`.

## Resume backups

Test the exported world on a separate server and check buildings, inventories
and scores. Stop the live server, put the new folder in `worlds/` if needed,
then set `level-name` in `server.properties` to its folder name. Keep the
original world until recovery is confirmed.

You can continue using the same backup folder after switching worlds.
For an unrelated world, we recommend moving the old backup folder aside
while stopped or choosing a fresh `storage.path` to keep histories separate.
Start the server and [take a new backup](../README.md#quick-start).

## Offline management

Use `python endkeep.py --repo backups/repo verify` to check compressed backups.
The offline `delete` and `rollover` commands operate on compressed backups only.
Rollover preserves pins. Explicit deletion can remove a pin.
Stop other repository users and [copy your backups](#copy-your-backups) first.
See `--help`. Installing the wheel with pip also provides the `endkeep` CLI;
placing it in `plugins/` alone does not.
