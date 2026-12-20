<img align="right" src="docs/images/endkeep.png" width="112" height="112" alt="">

# EndKeep

[![Build](https://github.com/ReallocAll/endkeep/actions/workflows/build.yml/badge.svg)](https://github.com/ReallocAll/endkeep/actions/workflows/build.yml)

EndKeep is an incremental backup plugin for [Endstone](https://github.com/EndstoneMC/endstone).
It backs up your Minecraft Bedrock world while players stay online and stores
changes instead of a full copy every time.

[Download](https://github.com/ReallocAll/endkeep/releases/latest) · [Installation](#installation) · [Quick start](#quick-start) · [Restore a world](docs/recovery.md)

## Storage efficiency

In an [eight-day test on one live server](docs/benchmarks/2026-12-49-snapshots/benchmark.md),
EndKeep stored **49 recovery points in 1.79 GiB**. All 49 were restored and verified.

The repository used **98.05% less space** than the 91.81 GiB of original captures
and **98.37% less** than the 109.58 GiB of separate TAR + Zstd-6 archives made
from restored worlds.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/benchmarks/2026-12-49-snapshots/cumulative-storage-dark.svg">
  <img src="docs/benchmarks/2026-12-49-snapshots/cumulative-storage.svg" alt="Across 49 recovery points, captures totaled 91.81 GiB and separate TAR + Zstd-6 archives totaled 109.58 GiB. EndKeep compressed objects grew from 1.690 to 1.766 GiB.">
</picture>

The chart tracks compressed objects. The 1.79 GiB total includes repository
metadata and filesystem allocation. Allow [extra disk space](docs/configuration.md#disk-space)
for pending captures, the cache and temporary files.

[Cache performance](docs/benchmarks/2026-12-native-cache/benchmark.md) · [October storage results](docs/benchmarks/2026-10-38-snapshots/benchmark.md)

## Features

- Back up the active world four times a day by default, or save a named backup on demand.
- Pin important backups and let scheduled maintenance compress and clean up the rest.
- Browse, verify and export backups from the [operator menu](docs/using-endkeep.md#in-game-menu) or console.
- Use English, Simplified Chinese or a [custom translation](docs/configuration.md#languages).
- [Restore a backup on restart](docs/recovery.md#restore-on-restart) (native Endstone only).
- [Pause backup writes](docs/recovery.md#copy-your-backups) while another tool copies the backup folder.
- Get [in-game alerts](docs/using-endkeep.md#administrator-alerts) when backups or maintenance fail.
- [Restore offline](docs/recovery.md#restore-without-endstone) even if the server cannot start.

## Installation

Requires **Endstone 0.11**, **Python 3.12–3.15** and internet access for dependencies.
Use x86-64 Windows or Linux (glibc 2.34 or newer on Linux).

Already installed? [Check the upgrade steps](docs/using-endkeep.md#updating-endkeep)
before replacing the wheel.

1. Download the `.whl` for your platform from the [latest release](https://github.com/ReallocAll/endkeep/releases/latest):
   - Windows: `*win_amd64.whl`
   - Linux: `*manylinux*x86_64.whl`
2. Place the wheel in your server's `plugins/` directory.
3. Restart Endstone.

## Quick start

Open `/backup` in game as an operator, or try these commands in the server console.

1. Run `backup create Before update` and wait for the backup number.
2. Run `backup list`. An asterisk marks a pinned backup. Manual backups are pinned by default.
3. Run `backup export 7`, replacing `7` with your number. EndKeep prints the new folder under `worlds/`.

You can export immediately. [Scheduled maintenance](docs/using-endkeep.md#automatic-backups)
compresses backups later. Use `backup unpin 7` when the normal retention policy should apply.

## Documentation

- [Using EndKeep](docs/using-endkeep.md): commands and troubleshooting
- [Configuration](docs/configuration.md): schedules, retention and storage
- [Recovery](docs/recovery.md): restore on restart, export, offline recovery and off-server copies

[Contributing](CONTRIBUTING.md) · [Changelog](CHANGELOG.md) · [Report an issue](https://github.com/ReallocAll/endkeep/issues)

## License

[MIT](LICENSE). The native engine includes separate dependency license notices.
