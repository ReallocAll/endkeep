<img align="right" src="docs/images/endkeep.png" width="112" height="112" alt="">

# EndKeep

[![Build](https://github.com/ReallocAll/endkeep/actions/workflows/build.yml/badge.svg)](https://github.com/ReallocAll/endkeep/actions/workflows/build.yml)

EndKeep is an incremental backup plugin for [Endstone](https://github.com/EndstoneMC/endstone).
It backs up your Minecraft Bedrock world while players stay online and stores
changes instead of a full copy every time.

[Download](https://github.com/ReallocAll/endkeep/releases/latest) · [Installation](#installation) · [Quick start](#quick-start) · [Restore a world](docs/recovery.md)

## Storage efficiency

In a [6½-day test on one live server](docs/benchmarks/2026-10-38-snapshots/benchmark.md),
EndKeep stored **38 recovery points in 0.721 GiB**, compared with **23.009 GiB**
for separate compressed backups (TAR + Zstd-6). All 38 were restored and verified.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/benchmarks/2026-10-38-snapshots/cumulative-storage-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="docs/benchmarks/2026-10-38-snapshots/cumulative-storage.svg">
  <img src="docs/benchmarks/2026-10-38-snapshots/cumulative-storage.svg" alt="Storage for 38 recovery points. EndKeep used 0.721 GiB compared with 23.009 GiB for separate compressed backups.">
</picture>

**96.87% less storage** for backup history in this test. The benchmark predates
the native engine and measures the repository alone. Actual savings vary;
allow [extra disk space](docs/configuration.md#disk-space) for other backup files.

## Features

- Automatic backups four times a day by default, plus manual snapshots.
- Scheduled maintenance and configurable retention.
- Backup verification and individual recovery point deletion.
- Online world exports and [standalone recovery](docs/recovery.md#restore-without-endstone).

## Installation

Requires **Endstone 0.11**, **Python 3.12–3.15** and internet access for dependencies.
Download the wheel for your platform from the [latest release](https://github.com/ReallocAll/endkeep/releases/latest).
The offline ZIP files are for recovery.

| Platform | Wheel | Install |
| --- | --- | --- |
| Windows x86-64 | `*win_amd64.whl` | pip; remove any EndKeep wheel from `plugins/`. |
| Linux x86-64 (glibc 2.34+) | `*manylinux*x86_64.whl` | `plugins/` or pip. |

For pip installation, stop the server and use its Python environment.
Replace `FILE.whl` with the downloaded filename:

```sh
python -m pip install --upgrade "./FILE.whl"
```

Start Endstone. See [updating EndKeep](docs/using-endkeep.md#updating-endkeep)
if you already have backups.

## Quick start

Automatic backups are enabled by default. To take a manual backup, use the
server console or an operator account:

1. Run `/backup status`. Check `enabled=True`, `capture=idle`, `repository=idle` and `health=HEALTHY`.
2. Run `/backup create` and wait for `Snapshot <id> captured` in the log.
3. Once idle, run `/backup maintenance` and wait for `maintenance complete` with `failures=0`.
4. Confirm the ID appears in `/backup list`. You can now [export it](docs/recovery.md#export-from-a-running-server).

[Scheduled maintenance](docs/using-endkeep.md#automatic-backups) normally handles step 3.

## Documentation

- [Using EndKeep](docs/using-endkeep.md): commands and troubleshooting
- [Configuration](docs/configuration.md): schedules, retention and storage
- [Recovery](docs/recovery.md): online exports and offline restores

[Contributing](CONTRIBUTING.md) · [Changelog](CHANGELOG.md) · [Report an issue](https://github.com/ReallocAll/endkeep/issues)

## License

[MIT](LICENSE). The native engine includes separate dependency license notices.
