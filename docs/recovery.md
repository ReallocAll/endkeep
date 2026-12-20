# Recovery

- [Restore on restart](#restore-on-restart) to replace the active world on native Endstone.
- [Export online](#export-from-a-running-server) if the server is running.
- [Restore offline](#restore-without-endstone) if Endstone won't start.
- [Restore an uncompressed backup](#uncompressed-backups) if capture finished but maintenance did not.

Online export and offline restore create a separate world. **Stop the server before
[switching worlds](#resume-backups).** Keep the original until recovery is confirmed.

Online backups capture the files Bedrock makes available. A command can
succeed before its effects reach those files. For example, a restored
scoreboard may show an earlier score. If a specific change must be present,
check an exported copy on a separate server before replacing the original.
Compression and deep verification cannot add changes that were still in memory.

## Restore on restart

Automatic restore supports native Endstone only. On compatibility layers,
use online export or the offline recovery tool.

1. Run `backup list` and check your choice with `backup info 7`.
2. Run `backup restore 7`, then `backup confirm` if prompted. Scheduled tasks
   pause while EndKeep prepares the replacement. Allow space for a complete world.
3. **Wait for the ready message** before restarting normally. Use `backup status`
   to check progress or `backup cancel` to withdraw the request before shutdown.
4. Check the startup log and `backup list`. By default the final world at
   shutdown becomes an unpinned backup. To keep it indefinitely, pin its number.

If `restore.backup_before_restore` is false, the previous world is discarded
after the switch. Keep that setting enabled unless you intend to lose changes.
Do not change the world name, backup path or plugin while a restore is pending.
A crash does not trigger another switch. If startup reports an import or switch
problem, stop the server and preserve both the active world and
`worlds/.endkeep-restore` before investigating. An import needs enough free
space for the old world plus the configured reserve.

## Copy your backups

1. Stop any offline tools. Run `backup freeze` and **wait for confirmation**
   that the repository is frozen. Players can keep playing.
2. Copy the entire backup folder (`backups/` by default), including `repo/`
   and `raw/`, to a separate location. Include `endkeep.py`, `bin/` and `endkeep-licenses/`.
3. Run `backup unfreeze` even if the copy fails. Scheduled tasks pause until
   you unfreeze. For long transfers, take a filesystem snapshot while frozen
   and upload that snapshot after resuming writes.

If the server or plugin restarts during the copy, repeat the copy. You can
also copy while Endstone and all offline tools are stopped.

## Export from a running server

Run `/backup list`, then `/backup export 7` to export backup 7. The command
prints the destination, normally `worlds/EndKeep-7/`. Repeated exports get a numeric
suffix. Export never changes the active world.

## Restore without Endstone

EndKeep installs and updates `endkeep.py` and both recovery engines in your
backup folder (`storage.path`, normally `backups/`) at startup. Copy the whole
folder to recover on Windows or Linux x86-64 with Python 3.9 or newer.

Stop Endstone or work on a separate copy. Open a terminal in the backup folder
and run `python endkeep.py` (`python3 endkeep.py` on Linux). Press Enter twice
to restore the latest backup into a new `restored-<number>` folder. Use L to
list backups, O to change folders or V to verify compressed backups.

The script reads the `repo/` beside it regardless of your working directory.
To recover an older copy without the script, run `python endkeep.py --repo
/path/to/old/backups/repo list` from a trusted installation and use the same
`--repo` option for restore. Replace `7` below with the backup number or omit
`--snapshot 7` to restore the latest backup.

### Linux

For scripted recovery:

```sh
python3 endkeep.py list
python3 endkeep.py restore restored-world --snapshot 7
```

### Windows (PowerShell)

```powershell
python endkeep.py list
python endkeep.py restore restored-world --snapshot 7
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

Use `python endkeep.py verify` to check compressed backups.
The offline `delete` and `rollover` commands operate on compressed backups only.
Rollover preserves pins. Explicit deletion can remove a pin.
Stop other repository users and [copy your backups](#copy-your-backups) first.
See `--help`. Installing the wheel with pip also provides the `endkeep` CLI;
placing it in `plugins/` alone does not.
