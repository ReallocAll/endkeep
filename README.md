# EndKeep

[![Build](https://github.com/ReallocAll/endkeep/actions/workflows/build.yml/badge.svg)](https://github.com/ReallocAll/endkeep/actions/workflows/build.yml)

EndKeep is an incremental world backup plugin for [Endstone](https://github.com/EndstoneMC/endstone).
It backs up Minecraft Bedrock worlds while the server is running, keeps recovery points
without storing a complete world copy each time, and lets you restore an earlier version.

## Installation

Requires **Endstone 0.11** and **Python 3.12–3.15**.

These instructions describe the native-engine version on `main`. For older
releases, use the documentation at the corresponding release tag.

Download the x86-64 plugin `.whl` matching your operating system from [Releases](https://github.com/ReallocAll/endkeep/releases/latest).
Installation requires internet access.

**Windows:** stop Endstone, activate the Python environment used to run it,
and install the downloaded wheel (replace `VERSION` with its actual version):

```sh
python -m pip install --upgrade "./endstone_endkeep-VERSION-py3-none-win_amd64.whl"
```

Remove any EndKeep wheel from `plugins/`, then restart Endstone.
Use the same steps for updates.

**Linux (glibc 2.34 or newer):** use the command above with the Linux wheel, or place the wheel in `plugins/` and restart
Endstone to install dependencies automatically.

Python 3.15 currently requires compiler tools to build Zstandard.
Before using the Linux `plugins/` method with Python 3.15, install it in the
server's Python environment: `python -m pip install "zstandard>=0.23,<1"`.

See [Using EndKeep](docs/using-endkeep.md) for commands and configuration.

## Quick start

Run these commands in the server console or as an operator:

```text
/backup status
/backup create
/backup list
```

`/backup create` takes a snapshot. EndKeep processes pending snapshots during
maintenance, which can also be started manually with `/backup maintenance`.
Automatic backups are enabled by default.

## Features

- **Online backups** — capture snapshots without shutting down your server.
- **Incremental storage** — save changes between recovery points to reduce disk usage.
- **Scheduled backups** — set backup times, retention and maintenance in a configuration file.
- **Verification** — check that stored recovery points can be read correctly.
- **Restore and export** — recover a world even when the server cannot start.

## Storage efficiency

In a real-world Bedrock server test spanning **156.2 hours**, **38 recovery points used just 0.721 GiB** with EndKeep, compared with **23.009 GiB** for 38 independently compressed full backups (TAR + Zstd-6).

That's **96.87% less storage** — **31.90× smaller** than independent full backups. This October 2026 benchmark predates the native engine and excludes its optional latest-state cache. Savings depend on world activity and backup history.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/benchmarks/2026-10-38-snapshots/cumulative-storage-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="docs/benchmarks/2026-10-38-snapshots/cumulative-storage.svg">
  <img src="docs/benchmarks/2026-10-38-snapshots/cumulative-storage.svg" alt="Cumulative storage for 38 EndKeep recovery points compared with independently compressed full backups.">
</picture>

[Benchmark results and methodology](docs/benchmarks/2026-10-38-snapshots/benchmark.md)

## Documentation

For server owners:

- [Using EndKeep](docs/using-endkeep.md) — commands and everyday backup management
- [Configuration](docs/configuration.md) — schedules, storage and retention
- [Recovery](docs/recovery.md) — export and offline restore

For contributors:

- [Contributing](CONTRIBUTING.md)
- [Changelog](CHANGELOG.md)

## License

EndKeep's source code is [MIT licensed](LICENSE). The native engine is distributed
with separate dependency license notices. Amulet's Python bindings are used only
by development reference tests, not by the installed plugin or offline bundle.
