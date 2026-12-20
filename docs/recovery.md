# Recovery

| Goal | Method |
| --- | --- |
| Replace the active world on native Endstone | [Restore on restart](#restore-on-restart) |
| Create a separate world while players stay online | [Export online](#export-from-a-running-server) |
| Recover without a running server | [Run the included script](#restore-without-endstone) |
| Copy backups to another machine | [Freeze writes](#copy-your-backups) |

Both [uncompressed](#uncompressed-backups) and compressed backups are ready to restore.

Online export and offline restore create a separate world. **Stop the server before
[switching worlds](#resume-backups).** Keep the original until recovery is confirmed.

Online backups capture the files Bedrock makes available. A command can
succeed before its effects reach those files. For example, a restored
scoreboard may show an earlier score. If a specific change must be present,
check an exported copy on a separate server before replacing the original.
Compression and deep verification cannot add changes that were still in memory.

## Restore on restart

**Automatic restore supports native Endstone only.** On LeviStone or other
compatibility layers, [export a world](#export-from-a-running-server) or
[restore offline](#restore-without-endstone).

Allow space under `worlds/` for the restored world. On startup, EndKeep saves
the previous world as an **unpinned backup** by default. This includes changes
saved at shutdown. The backup drive needs room for that copy plus the
`storage.min_free_space_gib` reserve.

**With `restore.backup_before_restore = false`, EndKeep discards the previous
world after the switch.**

1. In the console, run `backup list` and check the target with `backup info 7`.
   Replace `7` with your backup number.
2. Run `backup restore 7`, then `backup confirm` if prompted. Scheduled tasks
   pause until you cancel or restart. Keep the world name, storage path and
   plugin unchanged.
3. **Wait for “Restore ready” before restarting.** Check progress with
   `backup status`. EndKeep leaves the server running. To cancel, run
   `backup cancel` and wait for cancellation.
4. Stop the server normally and start it again. Check the startup log for
   `Restored` and, by default, `Previous world saved as`. Use `backup pin`
   with the **previous world's new number** to protect it from cleanup.

### If a restore fails

EndKeep does not retry the world switch on another restart. Check the startup log.

- **Original world is still active.** Check why the switch failed or was
  interrupted before requesting another restore.
- **Check `worlds/.endkeep-restore`.** The restored world may already be active.
  Stop the server and preserve both the active world and `worlds/.endkeep-restore`.
  If the previous world could not be saved due to low space, free space on the
  backup drive and restart to let EndKeep finish importing it. Check the log
  before removing any files.

## Copy your backups

With the server stopped and offline tools closed, copy the entire backup folder
(`backups/` by default). For a live server, use the console.

1. Close offline tools. Run `backup freeze` and **wait for “Repository frozen”**.
   Players can keep playing. To cancel while waiting, run `backup cancel`.
2. Copy the whole folder, including `repo/`, `raw/`, `endkeep.py`, `bin/` and
   `endkeep-licenses/`. For a long transfer, take a filesystem snapshot now
   and transfer that snapshot after resuming writes.
3. Run `backup unfreeze` even if copying fails. Scheduled tasks stay paused
   while frozen. If the server or plugin restarts during the copy, start over.
4. Run `python endkeep.py list` in the copy and test an [offline restore](#restore-without-endstone).

## Export from a running server

Run `/backup list`, then `/backup export 7` to export backup 7. The command
prints the destination, normally `worlds/EndKeep-7/`. Repeated exports get a numeric
suffix. Export never changes the active world.

## Restore without Endstone

At startup, EndKeep puts `endkeep.py` and both recovery engines in the backup
folder (`storage.path`, normally `backups/`). Use Python 3.9 or newer on x86-64
Windows or Linux (glibc 2.34 or newer). You can copy the folder between platforms.

1. Stop the server or use a separate copy. Open a terminal in the backup folder.
2. Run `python endkeep.py` on Windows or `python3 endkeep.py` on Linux.
3. Enter a backup number or press Enter for the latest. Press Enter again
   to create `restored-<number>` in the current directory, or enter a new path.
   The destination must not already exist.

Use **L** to list backups, **V** to verify compressed backups or **O** to open
another backup folder, including older copies without a script.

For scripts, `endkeep.py` reads the adjacent `repo/` regardless of the working
directory. To select another repository, put `--repo` before the command,
as in `python endkeep.py --repo "D:/old backups/repo" list`.
Replace `7` below with a number from `list` or omit `--snapshot 7` for the latest.

### Linux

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
Run `python endkeep.py --help` for commands. Installing the wheel with pip
also provides the `endkeep` CLI.
