# Configuration

EndKeep creates `plugins/endkeep/config.toml` on first startup. Edit the existing
settings in that file. When `/backup status` shows that capture and repository
work are idle, run `/backup reload`. Check the server log for any errors.

The examples below show individual sections of the [default file](../src/endstone_endkeep/config.toml).
Replace the matching lines in your file. Keep each section heading only once.

## Schedules

Choose when to capture the world and when to process those snapshots. The
server must be running at the scheduled times. EndKeep skips missed captures.

This example schedules four captures per day, processes pending snapshots at
12:30 and runs full maintenance at 23:30.

```toml
[capture]
times = ["10:00", "14:00", "18:00", "22:00"]

[maintenance]
times = ["23:30", "12:30"]
```

**The first entry in `maintenance.times` runs full maintenance**, even when
another entry is earlier in the day. Full maintenance processes snapshots,
applies retention, reclaims unused space and runs verification. Other entries
only process pending snapshots. Put the full run at a time when the server is quiet.

Use server-local, 24-hour `"HH:MM"` strings with leading zeros. Each list needs
at least one time and cannot contain duplicates. If both lists include the same
time, EndKeep requests capture first and queues maintenance until capture finishes.

Setting `enabled = false` at the top of the file blocks `/backup create` and
stops new scheduled captures and maintenance. You can still run maintenance,
verify backups, export worlds and manage history manually.

## Retention

A recovery point stays if **either** rule protects it. For example, with the
defaults, a server taking two backups a day keeps about two weeks of history
because the newest 28 points are protected. A server taking eight a day keeps
about 56 points because the last seven days are protected.

To keep the latest 14 recovery points regardless of age, edit the retention section.

```toml
[retention]
keep_days = 0
keep_last = 14
```

Use non-negative integers. Zero disables a rule, so at least one value must be
positive. EndKeep always keeps the newest point. Shortening retention can
remove older backups during the next full maintenance. Make an
[independent copy](recovery.md#copy-your-backups) first.

## Disk space

The [storage benchmark](benchmarks/2026-10-38-snapshots/benchmark.md) measures
`repo/`. When sizing your disk, allow space for the rest of `backups/` too.

| Under `storage.path` | What uses the space |
| --- | --- |
| `repo/` | Stored recovery points. The offline restore tool reads this directory. |
| `raw/` | Snapshots waiting for processing. Each can take roughly the size of the world. |
| `latest-state/` | A cache built from the repository. Enabled by default, it can take about as much space as the world. |
| `work/` | Temporary files used during processing. |
| `exports/` | Full worlds you exported. Move or remove finished exports yourself when you no longer need them. |
| `worker-owner/` | Lock used to prevent two instances from managing the same storage. |
| `scheduler-state.json` | Scheduled jobs already triggered and maintenance still queued. |
| `repository-health.json` | Details of a repository failure, if one has been recorded. |

Before capture, EndKeep checks that the next snapshot will fit while leaving
**5 GiB free** by default. If the pending count, age or free-space limit is
reached, it tries to process the oldest pending snapshots first. If processing
fails, it refuses the new capture rather than deleting pending recovery data.
If pending snapshots are piling up, check the
[backup status and logs](using-endkeep.md#disk-space-and-backup-health) and
consider scheduling maintenance more often. Avoid deleting files from `raw/`
or `repo/`.

If space is tight, set `cache_latest_state = false` under `[logical]`. Processing may
take longer because EndKeep has to read the backup history again. EndKeep can
rebuild the cache from `repo/`. The cache itself is not a recovery point.

Changing `path` under `[storage]` selects another backup folder. It does not move
existing backups. Use a [separate folder for a renamed world](recovery.md#resume-backups).

## Options

In the table, `capture.times` means the `times` key under `[capture]`.
Use positive integers for the free space reserve, thread count and both `raw` limits.

| Setting | Default | Meaning or allowed values |
| --- | --- | --- |
| `enabled` | `true` | Run the scheduler and allow manual captures. |
| `capture.times` | 12:00, 16:30, 20:30, 23:45 | Daily capture times. |
| `maintenance.times` | 06:00, 18:30 | Daily processing times. The first entry runs full maintenance. |
| `retention.keep_days` | 7 | Protect recovery points this many days old or newer. |
| `retention.keep_last` | 28 | Protect this many recent recovery points. |
| `storage.path` | `backups` | Non-empty path, absolute or relative to the server's working directory. |
| `storage.min_free_space_gib` | 5 | Free space reserve in GiB. |
| `worker.priority` | `background` | Priority for background processing. Choose `conservative`, `background`, `balanced` or `throughput`. |
| `logical.compression_level` | 6 | Integer from `-7` to `22` inclusive. |
| `logical.compression_threads` | 4 | Maximum compression threads. EndKeep can reduce this when memory is limited. |
| `logical.cache_latest_state` | `true` | Cache the latest world state for faster processing. |
| `raw.max_pending` | 18 | Process pending snapshots before another capture when the queue reaches this size. |
| `raw.max_age_days` | 3 | Process the oldest pending snapshots before another capture if they exceed this age. |
| `verify.mode` | `normal` | `normal` checks structure and file sizes. `deep` also reads stored data and checks each world state. |

## Anonymous statistics (bStats)

EndKeep uses Endstone's built-in [bStats reporting](https://bstats.org/plugin/bukkit/endkeep/34593)
to track plugin usage. It does not send world contents, backup files,
filesystem paths or snapshot names.

To disable reporting, edit Endstone's shared `plugins/bstats/config.toml`
and restart the server. This affects all plugins using Endstone's bStats integration.

```toml
enabled = false
```
