# Using EndKeep

EndKeep backs up the active Bedrock world, not your server configuration,
plugins or data stored outside the world.

## Automatic backups

Backups have two stages:

- **Capture:** copy the world files BDS makes available into `raw/`. Recent
  changes may still be in memory.
- **Maintenance:** process pending snapshots into `repo/` and remove their
  raw copies. Committed snapshots appear in `/backup list` as recovery points.

By default, EndKeep captures at 12:00, 16:30, 20:30 and 23:45, with maintenance
at 06:00 (full) and 18:30. Times are server-local. For example, the 20:30
capture normally becomes a recovery point the following morning.

See [schedules](configuration.md#schedules) and [retention](configuration.md#retention)
to change these defaults.

## Reading backup status

After `/backup create`, wait for `Snapshot <id> captured` in the log.
An example `/backup status` before the first maintenance:

```text
EndKeep: enabled=True capture=idle held=False repository=idle health=HEALTHY
raw_pending=1 generation=None snapshots=0
```

| Field | Meaning |
| --- | --- |
| `capture` / `held` | Capture state and whether BDS is holding saves. |
| `repository` | Current repository task or `idle`. |
| `health` | `HEALTHY` means no known repository failure. |
| `raw_pending` | Pending snapshots on disk. |
| `snapshots` | Committed recovery points. |
| `generation` | Repository revision; `None` before the first commit. |

To commit a pending snapshot immediately, wait until idle and run
`/backup maintenance`. Check `failures=0` in the completion log and confirm
the ID with `/backup list`.

## Commands

Run from the console or an account with `endkeep.admin` (operators by default).

| Command | Description |
| --- | --- |
| `/backup status` | Show backup status and progress. |
| `/backup create` | Request a capture. |
| `/backup list [page]` | List all recovery points, or 10 per page (newest first). |
| `/backup maintenance` | Process pending snapshots. |
| `/backup maintenance full` | Also apply retention, reclaim space and verify. |
| `/backup verify` | Check repository structure and file sizes. |
| `/backup verify deep` | Verify stored data and logical world states. |
| `/backup export <id> [fast\|balanced\|compact]` | Export a world to a separate folder. |
| `/backup delete <id>` | Preview deleting one point, except the last remaining point. |
| `/backup rollover <id>` | Preview deleting all points older than the selected one. |
| `/backup confirm` | Confirm a delete or rollover. |
| `/backup cancel` | Cancel a supported running repository task. |
| `/backup reload` | Reload configuration while idle. |

Before removing history, [copy your backups](recovery.md#copy-your-backups).
Review the preview (up to four IDs plus a count of the rest), then confirm
from the same account or console. A preview has no timeout but is replaced
by a new preview or invalidated by a generation change, reload or restart.
Cancellation does not clear a preview or undo a commit.

## Disk space and backup health

- **Low disk space:** check the [storage requirements](configuration.md#disk-space).
- **Pending count keeps growing:** check the first failed snapshot in the log.
  Processing stops at that snapshot. For a renamed world, see [resume backups](recovery.md#resume-backups).
- **`health=FAILED`:** preserve the backup folder and investigate the error.
  Maintenance and history changes are blocked until `/backup verify deep` passes.
  Do not remove the health marker.

Keep an [off-server copy](recovery.md#copy-your-backups) in case the disk fails.

## Restoring a world

See [Recovery](recovery.md) for online exports, offline restores and missing
pending snapshots.

## Updating EndKeep

Stop Endstone, [copy your backups](recovery.md#copy-your-backups) and replace
the old wheel in `plugins/` with the [new one](../README.md#installation).
Existing repositories need no format conversion. Restart and check
`/backup status` and `/backup list`.

## Server shutdown and plugin reload

Background tasks stop at safe points; an active commit finishes first.
Startup discards incomplete captures and processed raw copies, retaining
uncommitted snapshots. If another instance owns the repository, stop it
before retrying. Do not remove lock files to force startup.
