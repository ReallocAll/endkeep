# Using EndKeep

EndKeep backs up the active Bedrock world. Keep separate copies of your server
configuration, plugins and any data they store outside the world.

[Install EndKeep](../README.md#installation) · [Try your first backup](../README.md#quick-start) · [Recover a world](recovery.md)

## Automatic backups

A backup has two stages.

1. **Capture.** EndKeep copies the files Bedrock Dedicated Server (BDS) makes
   available through its save commands. This pending snapshot in `raw/` can take
   about as much space as the world. A change made just before capture may
   still be in memory.
2. **Maintenance.** EndKeep processes each pending snapshot and commits it to
   `repo/`. It now appears in `/backup list` as a **recovery point** you can
   export or restore. EndKeep then removes the processed copy from `raw/`.

The default schedule uses the server's local time.

| Time | What happens |
| --- | --- |
| 06:00 | Process pending snapshots, apply retention and check the repository. |
| 12:00, 16:30 | Capture the world. |
| 18:30 | Process pending snapshots. |
| 20:30, 23:45 | Capture the world. |

For example, the 20:30 snapshot will normally appear in `/backup list` after the
next morning's 06:00 maintenance. You can [change these times](configuration.md#schedules)
to suit your server. A backup time missed while the server is offline is skipped.

By default, EndKeep keeps everything from the past seven days and always retains
at least the most recent 28 recovery points if that many exist.

## Reading backup status

`/backup create` requests a capture. The message `EndKeep snapshot capture accepted.`
means the request is queued. Wait for `Snapshot <id> captured` in the server log.
Then check `/backup status`. Here's an example after the first capture, with the
storage path and engine details omitted.

```text
EndKeep: enabled=True capture=idle held=False repository=idle health=HEALTHY
raw_pending=1 generation=None snapshots=0
```

| Field | What to look for |
| --- | --- |
| `capture` and `held` | During capture, `held=True` means BDS is holding saves. Expect `capture=idle held=False` when it finishes. |
| `repository` | The current background job, or `idle`. Active jobs show progress below the status line. |
| `health` | `HEALTHY` means no known repository failure. Investigate [a failed check](#disk-space-and-backup-health) before changing history. |
| `raw_pending` | Snapshots on disk waiting for processing. Here, one is waiting. |
| `snapshots` | Recovery points in `/backup list`. The list is empty until maintenance commits the first snapshot. |
| `generation` | The revision of the stored history. `None` means there is no committed history yet. |

**Before a server update or a large edit**, you may want a recovery point right away.
Once capture and repository work are idle, run `/backup maintenance`. Wait for the
completion message, check `failures=0` and confirm that the captured ID appears in
`/backup list`. The example above should now show `raw_pending=0` and `snapshots=1`.
Use that ID for a [test restore](recovery.md#export-from-a-running-server).

## Commands

Run these from the server console or as an operator. The permission is `endkeep.admin`.

| Command | What it does |
| --- | --- |
| `/backup status` | Show progress, backup counts, repository health and storage location. |
| `/backup create` | Request an extra snapshot. |
| `/backup list` | Show recovery points and their IDs. |
| `/backup maintenance` | Process pending snapshots now. |
| `/backup maintenance full` | Also apply retention, reclaim unused storage and run the configured check. |
| `/backup verify` | Check the structure of the backup history, including file presence and sizes. |
| `/backup verify deep` | Read the stored data and verify the world state at each recovery point. |
| `/backup export <id> [fast\|balanced\|compact]` | Rebuild a world in a separate folder. |
| `/backup delete <id>` | Preview removing one recovery point. You can't delete the only remaining point. |
| `/backup rollover <id>` | Preview removing all recovery points older than the selected one. |
| `/backup confirm` | Apply your most recent delete or rollover preview. |
| `/backup cancel` | Request cancellation of a background job that supports it. |
| `/backup reload` | Reload the configuration while EndKeep is idle. |

Before deleting history, keep an [independent copy](recovery.md#copy-your-backups).
Review the affected IDs and run `/backup confirm` from the same account or console.
Previews have no time limit. A new preview replaces the previous one. Preview
again if `generation` changes, the plugin reloads or the server restarts.
You can cancel exports and uncommitted deletions or rollovers. Cancellation
cannot undo a committed change.

## Disk space and backup health

- **Low disk space.** EndKeep normally needs space for the next snapshot plus
  5 GiB free. Check the [storage breakdown](configuration.md#disk-space) and the
  server log if new captures stop.
- **Pending count keeps growing.** Look for the first failed snapshot in the log.
  EndKeep stops processing at that snapshot to preserve the order of the backups.
  If you recently changed the world name, check the [recovery instructions](recovery.md#resume-backups).
- **Duplicate ID.** If the log says a snapshot is `not newer than repository tail`
  and its ID is already listed, [preserve the pending snapshot](recovery.md#pending-snapshots)
  before reloading or restarting. Startup can remove a pending folder with an
  already committed ID. This can happen if two captures and the maintenance
  between them all fit within one second.
- **`health=FAILED`.** Preserve the backup folder and investigate the logged error.
  EndKeep blocks maintenance and history changes until `/backup verify deep` passes.
  Never delete the health marker to bypass this check.

**Keep an [off-server copy](recovery.md#copy-your-backups).** A disk failure can
take the world and local backups with it. If your newest capture is missing
from the list after a crash, check for a [pending snapshot](recovery.md#pending-snapshots).

## Restoring a world

You can [export a recovery point](recovery.md#export-from-a-running-server) while
the server is running or [restore offline](recovery.md#restore-without-endstone)
if it won't start. Both methods write a separate world folder. Stop the server
before switching worlds.

## Updating EndKeep

Stop Endstone, make an independent copy of the backup folder and follow the
[installation instructions](../README.md#installation) with the new wheel.
Existing repositories work without a format conversion. After restarting, check
`/backup status` and confirm that `/backup list` shows your history.

## Server shutdown and plugin reload

On shutdown or plugin reload, EndKeep stops background work at a safe point.
A change already being committed finishes first. On startup, EndKeep checks
the last committed history, removes incomplete captures and cleans up raw
folders whose IDs are already committed. Other pending snapshots remain
available for maintenance.

If another instance still owns the repository, stop that instance before retrying.
Never remove lock files or backup data to force startup.
