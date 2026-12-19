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

- Browse, name, pin and export backups from the [in-game menu](docs/using-endkeep.md#in-game-menu).
- Use English, Simplified Chinese or a [custom translation](docs/configuration.md#languages).

- Automatic backups four times a day by default, plus manual snapshots.
- Scheduled maintenance and configurable retention.
- Backup verification and individual recovery point deletion.
- Online world exports and [standalone recovery](docs/recovery.md#restore-without-endstone).

## Installation

Requires **Endstone 0.11**, **Python 3.12–3.15** and internet access for dependencies.

1. Download the `.whl` for your platform from the [latest release](https://github.com/ReallocAll/endkeep/releases/latest):
   - Windows: `*win_amd64.whl`
   - Linux: `*manylinux*x86_64.whl`
2. Place the wheel in your server's `plugins/` directory.
3. Restart Endstone.

See [updating EndKeep](docs/using-endkeep.md#updating-endkeep) for upgrades.
The offline ZIP is for [recovery](docs/recovery.md#restore-without-endstone).

Release packages target x86-64; Linux requires glibc 2.34 or newer.

## Quick start

Backups run automatically. Use `/backup` in game to open the operator menu.
From the console, try:

1. `backup create Before update` saves a named backup. Manual backups are pinned by default.
2. `backup list` shows recent backups. An asterisk marks a pinned backup.
3. `backup export latest` writes a separate world under `worlds/`.

You can [export](docs/recovery.md#export-from-a-running-server) as soon as capture finishes.
[Scheduled maintenance](docs/using-endkeep.md#automatic-backups) compresses backups later.

## Documentation

- [Using EndKeep](docs/using-endkeep.md): commands and troubleshooting
- [Configuration](docs/configuration.md): schedules, retention and storage
- [Recovery](docs/recovery.md): online exports and offline restores

[Contributing](CONTRIBUTING.md) · [Changelog](CHANGELOG.md) · [Report an issue](https://github.com/ReallocAll/endkeep/issues)

## License

[MIT](LICENSE). The native engine includes separate dependency license notices.
