<img align="right" src="docs/images/endkeep.png" width="112" height="112" alt="">

# EndKeep

[![Build](https://github.com/ReallocAll/endkeep/actions/workflows/build.yml/badge.svg)](https://github.com/ReallocAll/endkeep/actions/workflows/build.yml)

EndKeep is an incremental backup plugin for [Endstone](https://github.com/EndstoneMC/endstone)
that backs up your Minecraft Bedrock world while players stay online. After the
first backup, it stores only the changes, so you can keep more history without
saving a full copy every time.

[Download](https://github.com/ReallocAll/endkeep/releases/latest) · [Installation](#installation) · [Quick start](#quick-start) · [Restore a world](docs/recovery.md)

## Storage efficiency

In a [6½-day test on one live server](docs/benchmarks/2026-10-38-snapshots/benchmark.md),
EndKeep stored **38 recovery points in 0.721 GiB**. Saving each one as a separate
compressed archive (TAR + Zstd-6) took **23.009 GiB**. The restore tool rebuilt
and verified each recovery point independently.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/benchmarks/2026-10-38-snapshots/cumulative-storage-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="docs/benchmarks/2026-10-38-snapshots/cumulative-storage.svg">
  <img src="docs/benchmarks/2026-10-38-snapshots/cumulative-storage.svg" alt="Storage for 38 recovery points. EndKeep used 0.721 GiB compared with 23.009 GiB for separate compressed backups.">
</picture>

That's **96.87% less space for backup history** on this server. The October 2026
test predates the native engine and measures the repository alone. Allow
[extra disk space](docs/configuration.md#disk-space) for the default cache,
pending snapshots and exports. Savings vary with world activity.

## Features

- Capture the world four times a day by default, or take an extra backup before a big edit.
- Schedule maintenance for quieter hours. The native engine runs in separate processes.
- Verify your backups and restore an earlier world to a separate folder.
- Set a retention policy or [delete an individual recovery point](docs/using-endkeep.md#commands).
- [Restore without Endstone](docs/recovery.md#restore-without-endstone) if the server won't start.

## Installation

You'll need **Endstone 0.11**, **Python 3.12–3.15**, and internet access to install dependencies.
Download the wheel (`.whl`) for your platform from the [latest release](https://github.com/ReallocAll/endkeep/releases/latest).
The `endkeep-offline-*.zip` files are for recovery. If you're
[updating EndKeep](docs/using-endkeep.md#updating-endkeep), make a copy of your backups first.

| Server | File to download | Installation |
| --- | --- | --- |
| Windows x86-64 | `*win_amd64.whl` | Use pip as shown below. Remove any EndKeep wheel from `plugins/`. |
| Linux x86-64 with glibc 2.34+ | `*manylinux*x86_64.whl` | Place the wheel in `plugins/` and restart Endstone, or use pip. |

**Installing with pip** works on both platforms. Stop the server and activate the
Python environment that runs Endstone. In the download directory, replace
`FILE.whl` with the name of your downloaded file and run this command.

```sh
python -m pip install --upgrade "./FILE.whl"
```

Start Endstone after installation.

## Quick start

Automatic backups are enabled by default. To take your first backup, use the
server console or an operator account. Wait for each step to finish, and use
`/backup status` to check progress.

1. Run `/backup status`. Check that backups are enabled (`enabled=True`), both capture and repository are `idle`, and `health=HEALTHY`.
2. Run `/backup create`. Wait for `Snapshot <id> captured` in the server log.
3. Once capture and repository work are idle, run `/backup maintenance`. Wait for `maintenance complete` with `failures=0`.
4. Run `/backup list` and check that the new ID appears. You can now [export that world](docs/recovery.md#export-from-a-running-server).

Normally, [scheduled maintenance](docs/using-endkeep.md#automatic-backups) handles
step 3. If the list is empty, check [`raw_pending`](docs/using-endkeep.md#reading-backup-status)
to see how many snapshots are waiting for maintenance.

## Documentation

- [Using EndKeep](docs/using-endkeep.md) covers commands, schedules and backup health.
- [Configuration](docs/configuration.md) explains timing, disk space and retention with examples.
- [Recovery](docs/recovery.md) covers online exports, offline restores and resuming backups.

[Contributing](CONTRIBUTING.md) · [Changelog](CHANGELOG.md) · [Report an issue](https://github.com/ReallocAll/endkeep/issues)

## License

EndKeep's source code is [MIT licensed](LICENSE). The native engine ships with
separate license notices for its dependencies.
