# Contributing

Install Git and [uv](https://docs.astral.sh/uv/). EndKeep supports Endstone 0.11
and Python 3.12–3.15.

```sh
git clone https://github.com/ReallocAll/endkeep.git
cd endkeep
uv venv --python 3.14
uv pip install --python .venv -e ".[dev]"
uv run --no-sync ruff check src tests tools
uv run --no-sync ruff format --check src tests tools
uv run --no-sync pytest
```

Amulet is a development reference dependency only. Use `uv pip install`:
`uv lock` may reject its version metadata.

Include tests for behavior changes and follow the [release checks](docs/manual-validation.md)
for backup and recovery changes. Report bugs through [GitHub Issues](https://github.com/ReallocAll/endkeep/issues);
see [SECURITY.md](SECURITY.md) for security reports.

## Native engine

Editable installs support the Python reference path. Build the
[native engine](tools/native_engine/README.md) bundle before native tests
or wheel packaging. Run commands from the repository root.

### Linux x86-64

Build with the [CI build script](tools/native_engine/build-linux.sh):

```sh
docker run --rm -v "$PWD:/io" -w /io quay.io/pypa/manylinux_2_28_x86_64 \
  bash tools/native_engine/build-linux.sh
export ENDKEEP_NATIVE_BUNDLE="$PWD/build/native-bundle"
export ENDKEEP_NATIVE_REPLAY="$ENDKEEP_NATIVE_BUNDLE/bin/endkeep-replay"
```

If needed, restore ownership of Docker-generated `build/` files before packaging.

### Windows x86-64

Use MSVC x64 tools, NASM, CMake, Ninja and vcpkg. Set `VCPKG_INSTALLATION_ROOT`
and follow **Build Windows native bundle** in the
[native build action](.github/actions/native-engine/action.yml).
Then set:

```powershell
$env:ENDKEEP_NATIVE_BUNDLE = "$PWD\build\native-bundle"
$env:ENDKEEP_NATIVE_REPLAY = "$env:ENDKEEP_NATIVE_BUNDLE\bin\endkeep-replay.exe"
```

### Test and package

```sh
uv run --no-sync pytest
uv run --no-sync python -m build --wheel
uv run --no-sync python tools/build_offline.py --output build/endkeep-offline.py --native-bundle build/native-bundle
```

Test the wheel and offline archive without Amulet. See the
[release workflow](.github/workflows/release.yml) for platform checks and Linux wheel repair.
