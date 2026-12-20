# Configuration

Edit `plugins/endkeep/config.toml`, created on first startup.
Run `/backup reload` when EndKeep is idle and check the log for errors.
Use the [default configuration](../src/endstone_endkeep/config.toml) as a reference.
Startup and reload add missing settings and comments.

## Languages

To add a language,
copy `plugins/endkeep/languages/en_US.toml`, name it after a locale and
translate the values. Keep placeholders such as `{id}`. Players use their
client locale when available. Missing strings fall back to English.

For example, save the following as `plugins/endkeep/languages/fr_FR.toml`:

```toml
create = "Créer une sauvegarde"
exported = "Monde exporté vers {path}"
```

Set `language = "fr_FR"` at the top of the config for the console and run
`/backup reload`. Keep keys unchanged. Invalid placeholders generate a warning.
EndKeep adds missing built-in translations without overwriting edits.

## Confirmations

EndKeep asks before deleting backups, rolling over history, renumbering or
restoring. Set `require_confirmation` to `false` to skip these prompts,
including in the operator menu. Restore still waits for a normal restart.
[Offline commands](recovery.md#offline-management) have their own prompts.

```toml
[commands]
require_confirmation = true
```

## Schedules

This schedule takes four backups a day, compresses at 12:30 and runs full
maintenance at 23:30.

```toml
[capture]
times = ["10:00", "14:00", "18:00", "22:00"]

[maintenance]
times = ["23:30", "12:30"]
```

The first entry in `maintenance.times` runs full maintenance, including cleanup
and verification. Later entries only compress backups. Keep the full run first
even if it falls later in the day.

Use unique, server-local 24-hour `HH:MM` strings with leading zeros and at
least one entry per list. Missed scheduled times are skipped. When both
jobs are due together, EndKeep requests capture first and queues maintenance
until capture finishes.

`enabled = false` disables scheduled work and manual capture. Other manual
commands remain available. A queued maintenance task waits until scheduling
is enabled again. Set `capture.skip_if_inactive = true` to skip a scheduled
backup if no players were online since the last capture or server start.
An empty repository still gets its first backup.

## Retention

By default, EndKeep keeps every backup from the last seven days and the
latest 28 unpinned backups. Pinned backups are always kept during cleanup.
For example, with `keep_days = 0`, `keep_last = 14` and three pinned backups,
full maintenance keeps 17 backups once there are enough unpinned backups.

To keep the latest 14 unpinned backups plus any pins, use these settings.

```toml
[retention]
keep_days = 0
keep_last = 14
```

Use non-negative integers, with at least one positive value. Zero disables
that rule. EndKeep always keeps the newest backup. Shorter retention can
delete history at the next full maintenance. [Copy your backups](recovery.md#copy-your-backups) first.

## Disk space

Allow space for more than the compressed repository:

| Under `storage.path` | Contents |
| --- | --- |
| `repo/` | Compressed backups and the catalog of numbers, names and pins. |
| `raw/` | Uncompressed backups, each roughly world-sized. |
| `latest-state/` | Rebuildable cache, roughly world-sized; enabled by default. |
| `work/` | Temporary processing files. |
| `endkeep.py`, `bin/`, `endkeep-licenses/` | [Offline recovery tools](recovery.md#restore-without-endstone) and license notices. |

EndKeep reserves 5 GiB by default in addition to the next capture's size.
When pending count, age or free-space limits are reached, it tries to process
the oldest uncompressed backups. If that fails, it refuses the new capture
rather than deleting uncompressed data. Do not delete files from `raw/` or `repo/`.

Schedule maintenance more often if uncompressed backups accumulate. To reduce
disk usage, disable `logical.cache_latest_state` at the cost of slower processing.
EndKeep can rebuild the cache from compressed backups.

Both storage paths may be absolute or relative to the server directory.
Changing `storage.path` selects another repository. To move existing backups,
stop the server, copy the entire folder to the new location and update the
path. Check `/backup list` after restarting. Keep the original until you have
tested a restore. For a different world, see [switching worlds](recovery.md#resume-backups).

## Options

Dotted names indicate TOML section and key, e.g. `capture.times`.

| Setting | Default | Allowed values / meaning |
| --- | --- | --- |
| `language` | `en_US` | Console and fallback locale. Includes `zh_CN`. |
| `capture.pin_manual` | `true` | Pin manual backups by default. |
| `capture.skip_if_inactive` | `false` | Skip scheduled capture without player activity. |
| `commands.require_confirmation` | `true` | Ask before delete, rollover, renumber and restore. |
| `restore.backup_before_restore` | `true` | [Save the previous world](recovery.md#restore-on-restart) as an unpinned backup. `false` discards it after the switch. |
| `notifications.notify_admins` | `true` | Send [in-game alerts](using-endkeep.md#administrator-alerts) to players with `endkeep.admin`. |
| `storage.export_path` | `worlds` | Parent folder for exported worlds. |
| `enabled` | `true` | Enable scheduling and manual capture. |
| `capture.times` | 12:00, 16:30, 20:30, 23:45 | Daily capture times. |
| `maintenance.times` | 06:00, 18:30 | Maintenance times; first is full. |
| `retention.keep_days` | 7 | Days of history to protect. |
| `retention.keep_last` | 28 | Recent unpinned backups to protect. |
| `storage.path` | `backups` | Non-empty path, absolute or relative to the server directory. |
| `storage.min_free_space_gib` | 5 | Free-space reserve (GiB, positive integer). |
| `worker.priority` | `background` | `conservative`, `background`, `balanced`, `throughput`. |
| `logical.compression_level` | 6 | Integer from -7 to 22. |
| `logical.compression_threads` | 4 | Positive integer; maximum compression threads (reduced under memory pressure). |
| `logical.cache_latest_state` | `true` | Cache latest world state. |
| `raw.max_pending` | 18 | Uncompressed backup limit (positive integer). |
| `raw.max_age_days` | 3 | Uncompressed backup age limit in days (positive integer). |
| `verify.mode` | `normal` | `normal`: structure and file sizes; `deep`: stored data and world states. |

## Anonymous statistics (bStats)

EndKeep uses Endstone's [bStats integration](https://bstats.org/plugin/bukkit/endkeep/34593)
for usage statistics, not world data, backup files, paths or snapshot names.
To opt out, set `enabled = false` in `plugins/bstats/config.toml` and restart.
This disables reporting for all plugins using that integration.
