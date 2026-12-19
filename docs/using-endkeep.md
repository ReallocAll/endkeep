# Using EndKeep

EndKeep backs up the active Bedrock world, not your server configuration,
plugins or data stored outside the world.

## Automatic backups

By default EndKeep captures the active world at 12:00, 16:30, 20:30 and 23:45
in server-local time. Recent changes may still be in memory. A finished capture
is ready to export. Maintenance compresses it at 06:00 or 18:30 without changing
its number. The first scheduled maintenance also cleans up and verifies backups.

See [schedules](configuration.md#schedules) and [retention](configuration.md#retention).

## In-game menu

Run `/backup` as an operator. Choose **Create backup**, enter an optional
name and check **Keep permanently** to protect it from automatic cleanup.
Open **Browse backups** or filter by date (`YYYY-MM-DD`, server time),
manual creation or pinned status. Select a backup to rename, pin, unpin,
export or delete it. Deleting a pinned backup does not require unpinning it.

**Export world** offers Fast, Balanced and Compact for compressed backups.
Uncompressed backups copy directly. Use **Backup status** to refresh progress
or cancel a running task when available. **Maintenance and verification**
includes compression, full maintenance and both verification modes.
Full maintenance applies your retention policy and can delete expired backups.

## Reading backup status

Run `/backup` for the operator menu or a console summary. Use `/backup status`
for activity and schedules. `/backup stats` measures files under the backup
folder. Exported worlds outside that folder are excluded.

## Commands

Use `/backup help` for all commands. Omit the slash in the console.
Use a number, the original timestamp ID or `latest` to select a backup.
Numbers stay assigned until an operator runs `/backup renumber`.

| Example | Result |
| --- | --- |
| `/backup create Before update` | Save a named backup. The name is optional. |
| `/backup list 2` | Show the second page, newest first. |
| `/backup list pinned` | Show pinned backups. Other filters include `manual`, `all` and dates like `2026-12-19`. |
| `/backup find 2026-12-19 16:30` | Find the last backup at or before that time. |
| `/backup info 7` | Show the world, creator and retention status. |
| `/backup rename 7 Spawn rebuild` | Change the display name. |
| `/backup pin 7` | Exclude this backup from automatic cleanup and rollover. |
| `/backup unpin 7` | Apply ordinary retention again. |
| `/backup export 7` | Create a separate world. |
| `/backup prune` | Preview how many compressed backups would expire. |
| `/backup delete 7` | Delete this backup, even if pinned. |
| `/backup rollover 7` | Remove earlier unpinned compressed backups. Choose a compressed target. |
| `/backup maintenance full` | Compress, clean up and verify. Omit `full` for compression only. |
| `/backup verify deep` | Verify compressed backup contents. |
| `/backup cancel` | Request cancellation of active work. |
| `/backup reload` | Reload settings and language files while idle. |

[Copy your backups](recovery.md#copy-your-backups) before removing history.
By default, use `/backup confirm` from the same account or console to approve
a deletion, rollover or renumbering. Repeat the original command if the
backup list changes. Cancellation cannot undo committed changes.

## Disk space and backup health

- **Low disk space:** check the [storage requirements](configuration.md#disk-space).
- **Uncompressed backups keep accumulating:** check the first failed snapshot in the log.
  Processing stops at that snapshot. For a renamed world, see [resume backups](recovery.md#resume-backups).
- **Verification failed:** preserve the backup folder and investigate the error.
  Maintenance and history changes are blocked until `/backup verify deep` passes.
  Do not remove the health marker.

Keep an [off-server copy](recovery.md#copy-your-backups) in case the disk fails.

## Restoring a world

See [Recovery](recovery.md) for online exports, offline restores and uncompressed
backups.

## Updating EndKeep

Stop Endstone, [copy your backups](recovery.md#copy-your-backups) and replace
the old wheel in `plugins/` with the [new one](../README.md#installation).
On upgrade from 0.5, keep the complete backup folder. EndKeep assigns numbers
to existing backups in chronological order. Old backups are unpinned because
their origin was not recorded. Pin important ones before the next full maintenance.
New manual backups are pinned by default. Check disk space regularly.
Exports now go to `worlds/`. Previous exports remain in `backups/exports/`.
Keep `repo/catalog.json` with the repository to preserve names, numbers and pins.
Older versions ignore pins and cannot read mixed-world history. Before downgrading,
restore the matching pre-upgrade copy in a separate location. Restart and check
`/backup status` and `/backup list`.

## Server shutdown and plugin reload

Background tasks stop at safe points; an active commit finishes first.
Startup discards incomplete captures and processed raw copies, retaining
uncommitted snapshots. If another instance owns the repository, stop it
before retrying. Do not remove lock files to force startup.
