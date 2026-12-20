# Using EndKeep

EndKeep backs up the active Bedrock world, not your server configuration,
plugins or data stored outside the world.

## Automatic backups

By default EndKeep captures the active world at 12:00, 16:30, 20:30 and 23:45
in server-local time. Recent changes may still be in memory. A finished capture
is ready to export. Maintenance compresses it at 06:00 or 18:30 without changing
its number. The first entry in `maintenance.times` also runs cleanup and verification.

See [schedules](configuration.md#schedules) and [retention](configuration.md#retention).

## In-game menu

Run `/backup` as an operator. Choose **Create backup**, enter an optional
name and check **Keep permanently** to protect it from automatic cleanup.
Open **Browse backups** or filter by date (`YYYY-MM-DD`, server time),
manual creation or pinned status. Select a backup to rename, pin, unpin,
export, restore or delete it. Deleting a pinned backup does not require unpinning it.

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

Use `/backup help` for all commands or `/backup help restore` for a specific example. Omit the slash in the console.
Use a number, the original timestamp ID or `latest` to select a backup.
Deleting a backup leaves a gap in the numbering. Use the timestamp ID for
scripts that must keep referring to the same backup after renumbering.

| Example | Result |
| --- | --- |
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
| `/backup restore 7` | [Restore on the next normal restart](recovery.md#restore-on-restart). |
| `/backup freeze` | Wait for writes to finish before [copying the repository](recovery.md#copy-your-backups). |
| `/backup unfreeze` | Resume writes after copying. |
| `/backup cancel` | Cancel a pending freeze, restore, confirmation or running task. |
| `/backup reload` | Reload settings and language files while idle. |

[Copy your backups](recovery.md#copy-your-backups) before removing history.
By default, use `/backup confirm` from the same account or console to approve
a deletion, rollover, renumbering or restore. Repeat the command if the
backup list changes. Upgrade preserves `commands.confirm_delete` as
`commands.require_confirmation`. **A previous false setting now also skips
confirmation for renumbering and restore.** EndKeep protects
the last backup and the only compressed backup. If other backups are still
uncompressed, run `/backup maintenance` before deleting the last compressed one.

`/backup cancel` stops a running task at a safe point. Changes already committed
remain in effect. Use `/backup unfreeze` once frozen.

Players with `endkeep.admin` receive alerts for outstanding failures even if
they join later. Check the console for details. Set `notifications.notify_admins`
to false to keep reports in the console only.

## Disk space and backup health

- **Low disk space:** check the [storage requirements](configuration.md#disk-space).
- **Uncompressed backups keep accumulating:** check the first failed snapshot in the log.
  Compression stops there and cleanup is deferred. Preserve the source folder and correct the reported error before retrying.
- **Verification failed:** preserve the backup folder and investigate the error.
  Maintenance and history changes are blocked until `/backup verify deep` passes.
  Do not remove the health marker.

Keep an [off-server copy](recovery.md#copy-your-backups) in case the disk fails.

## Restoring a world

See [Recovery](recovery.md) for online exports, offline restores and uncompressed
backups.

## Updating EndKeep

1. Stop the server and [copy the complete backup folder](recovery.md#copy-your-backups).
   Keep a copy of `plugins/endkeep/config.toml` and the old wheel.
2. Replace the wheel in `plugins/` with the [new one](../README.md#installation).
   Start the server. EndKeep adds missing settings and comments to your config.
3. Check `/backup status` and `/backup list`. Pin any backups you want to keep
   before the next full maintenance.

### Upgrading from 0.5

Existing backups receive numbers in chronological order. They start unpinned.
New manual backups are pinned by default. Keep `repo/catalog.json` with the
repository to preserve names, numbers and pins. Older versions ignore pins and
cannot read mixed-world history. To roll back, use a separate pre-upgrade copy.

New exports go to `worlds/`. Old exports stay in `backups/exports/`.
Set `storage.export_path` to `"backups/exports"` to use that parent folder again.

## Server shutdown and plugin reload

Background tasks stop at safe points; an active commit finishes first.
Startup discards incomplete captures and processed raw copies, retaining
uncommitted snapshots. If another instance owns the repository, stop it
before retrying. Do not remove lock files to force startup.
