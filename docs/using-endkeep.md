# Using EndKeep

EndKeep backs up the active Bedrock world. Back up server settings, plugins
and data outside the world separately.

## Automatic backups

By default EndKeep captures the active world at 12:00, 16:30, 20:30 and 23:45
in server-local time. Recent changes may still be in memory. A finished capture
is ready to export. Maintenance compresses it at 06:00 or 18:30 without changing
its number. The first entry in `maintenance.times` also runs cleanup and verification.

See [schedules](configuration.md#schedules) and [retention](configuration.md#retention).

## In-game menu

Run `/backup` or `/backup gui` in game as an operator. Choose **Create backup**, enter an optional
name and check **Keep permanently** to protect it from automatic cleanup.
Open **Browse backups** or filter by date (`YYYY-MM-DD`, server time),
manual creation or pinned status. Select a backup to rename, pin, unpin,
export, [restore on restart](recovery.md#restore-on-restart) (native Endstone only)
or delete it. Deleting a pinned backup does not require unpinning it.

**Export world** offers Fast, Balanced and Compact for compressed backups.
Uncompressed backups copy directly. Use **Backup status** to refresh progress
or cancel a running task when available. **Maintenance and verification**
includes compression, full maintenance and both verification modes.
Full maintenance applies your retention policy and can delete expired backups.

## Reading backup status

Run `/backup` for the operator menu or a console summary. Use `/backup status`
for activity and schedules. `/backup stats` measures files under the backup
folder. Exported worlds outside that folder are excluded. Verification checks
compressed backups only. For example, with 54 backups and 5 awaiting compression,
a successful check reports 49 verified backups.

## Commands

Omit the slash in the console. Run `/backup help` to list commands or
`/backup help restore` for usage and an example.
Use a number, the original timestamp ID or `latest` to select a backup.
Deleting a backup leaves a gap in the numbering. Use the timestamp ID for
scripts that must keep referring to the same backup after renumbering.

| Example | Result |
| --- | --- |
| `/backup confirm` | Approve your pending operation. |
| `/backup create Before update` | Save a named backup. The name is optional. |
| `/backup list` | Show the ten newest backups. An asterisk marks a pin. |
| `/backup list 2` | Show the second page, newest first. |
| `/backup list pinned` | Show pinned backups. Other filters include `manual`, `all` and dates like `2026-12-19`. |
| `/backup find 2026-12-19 16:30` | Find the last backup at or before that time. |
| `/backup info 7` | Show the world, creator and retention status. |
| `/backup rename 7 Spawn rebuild` | Change the display name. |
| `/backup pin 7` | Exclude this backup from automatic cleanup and rollover. |
| `/backup unpin 7` | Apply ordinary retention again. |
| `/backup export 7` | Create a separate world. |
| `/backup renumber` | Reassign consecutive numbers from oldest to newest. |
| `/backup prune` | Preview how many compressed backups would expire. |
| `/backup delete 7` | Delete this backup, even if pinned. |
| `/backup rollover 7` | Remove earlier unpinned compressed backups. Choose a compressed target. |
| `/backup maintenance full` | Compress, clean up and verify. Omit `full` for compression only. |
| `/backup verify deep` | Verify compressed backup contents. |
| `/backup restore 7` | [Prepare a restore](recovery.md#restore-on-restart) on native Endstone. Restart only when ready. |
| `/backup freeze` | Wait for writes to finish before [copying the repository](recovery.md#copy-your-backups). |
| `/backup unfreeze` | Resume writes after copying. |
| `/backup cancel` | Cancel a pending freeze, restore, confirmation or running task. |
| `/backup reload` | Reload settings and language files while idle. |

[Copy your backups](recovery.md#copy-your-backups) before removing history.
By default, confirm deletion, rollover, renumbering or restore with
`/backup confirm` from the same account or console. If the backup list changes,
review the target and repeat the original command. See
[confirmation settings](configuration.md#confirmations).

EndKeep protects the last backup and the only compressed backup. If other
backups are still uncompressed, run `/backup maintenance` before deleting
the last compressed one.

`/backup cancel` stops a running task at a safe point. Committed changes remain
in effect. Once the repository is frozen, use `/backup unfreeze`.

## Administrator alerts

Players with `endkeep.admin` receive in-game alerts when backups or maintenance
fail and when the problem clears. Administrators who join later see unresolved
failures. If no administrator is online after a restore, EndKeep keeps the
result across restarts until an administrator receives it. Backup numbers in
these messages refer to the time of the restore. Check the server log for details.
Set `notifications.notify_admins = false` to disable in-game alerts.

## Disk space and backup health

- **Low disk space:** check the [storage requirements](configuration.md#disk-space).
- **Uncompressed backups keep accumulating:** check the first failed snapshot in the log.
  Compression stops there and cleanup is deferred. Preserve the source folder and correct the reported error before retrying.
- **Verification failed:** preserve the backup folder and investigate the error.
  Maintenance and history changes are blocked until `/backup verify deep` passes.
  Do not remove the health marker.

Keep an [off-server copy](recovery.md#copy-your-backups) in case the disk fails.

## Restoring a world

On native Endstone, [restore on restart](recovery.md#restore-on-restart) to
replace the active world. To keep the current world running, [export a copy](recovery.md#export-from-a-running-server).
If the server cannot start, [restore offline](recovery.md#restore-without-endstone).

## Updating EndKeep

**Check confirmations before upgrading from 0.6.** EndKeep renames
`commands.confirm_delete` to [`commands.require_confirmation`](configuration.md#confirmations)
and keeps its value. If you set it to `false`, renumbering and restore will
also skip confirmation. Set it to `true` before upgrading to keep those prompts.

1. Stop the server and [copy the complete backup folder](recovery.md#copy-your-backups).
   Keep a copy of `plugins/endkeep/config.toml` and the old wheel.
2. Replace the wheel in `plugins/` with the [new one](../README.md#installation).
   Start the server. EndKeep adds missing settings and comments to your config.
3. Check that `endkeep.py` and `bin/` appear in your backup folder. Include
   them in future [off-server copies](recovery.md#copy-your-backups).
4. Check `/backup status` and `/backup list`. Pin any backups you want to keep
   before the next full maintenance.

### Upgrading from 0.5

Existing backups receive numbers in chronological order. They start unpinned.
New manual backups are pinned by default. Keep `repo/catalog.json` with the
repository to preserve names, numbers and pins. Older versions ignore pins and
cannot read mixed-world history. To roll back, use a separate pre-upgrade copy.

New exports go to `worlds/`. Old exports stay in `backups/exports/`.
Set `storage.export_path` to `"backups/exports"` to use that parent folder again.

## Server shutdown and plugin reload

Background tasks stop at safe points. An active commit finishes first.
Startup discards incomplete captures and processed raw copies, retaining
uncommitted snapshots. If another instance owns the repository, stop it
before retrying. Do not remove lock files to force startup.
