# Contributing

Bug reports, fixes and documentation improvements are welcome.

EndKeep requires Endstone 0.11 and Python 3.12–3.15. Install Git and
[uv](https://docs.astral.sh/uv/) before setting up a development checkout.

```sh
git clone https://github.com/ReallocAll/endkeep.git
cd endkeep
uv venv --python 3.14
uv pip install --python .venv -e ".[dev]"
uv run --no-sync ruff check src tests tools
uv run --no-sync ruff format --check src tests tools
uv run --no-sync pytest
```

Open a pull request with a short explanation of the change and tests for
new behavior. Changes affecting backups or recovery should also be exercised
on a disposable repository. See [Release checks](docs/manual-validation.md).

For bugs, use [GitHub Issues](https://github.com/ReallocAll/endkeep/issues).
For security reports, see [SECURITY.md](SECURITY.md).

Only the development reference tests need Amulet's Python bindings. Some
versions of `uv lock` reject the reference package's version metadata.
Use `uv pip install` as shown above.

## Native engine

Editable installs support the Python reference implementation. Build the
[native engine](tools/native_engine/README.md) bundle to test the native path or
package a release wheel. Start from a clean checkout with the development environment
above. Run the following commands from the repository root.

### Linux x86-64

Run the [Linux build script](tools/native_engine/build-linux.sh) in the same
manylinux container as CI. It fetches pinned dependencies, runs CTest and
installs the executable and dependency notices in `build/native-bundle/`.

```sh
docker run --rm -v "$PWD:/io" -w /io quay.io/pypa/manylinux_2_28_x86_64 \
  bash tools/native_engine/build-linux.sh
export ENDKEEP_NATIVE_BUNDLE="$PWD/build/native-bundle"
export ENDKEEP_NATIVE_REPLAY="$ENDKEEP_NATIVE_BUNDLE/bin/endkeep-replay"
```

If Docker created root-owned build files, restore ownership of the generated
`build/` directory before running the packaging steps as your user.

### Windows x86-64

Use the **Build Windows native bundle** step in the
[native build action](.github/actions/native-engine/action.yml) for the pinned
ISA-L build and CMake commands. You'll need MSVC with the x64 C++ tools, NASM,
CMake, Ninja and vcpkg. Set `VCPKG_INSTALLATION_ROOT` to your vcpkg directory.
After the bundle is installed, set these variables in PowerShell.

```powershell
$env:ENDKEEP_NATIVE_BUNDLE = "$PWD\build\native-bundle"
$env:ENDKEEP_NATIVE_REPLAY = "$env:ENDKEEP_NATIVE_BUNDLE\bin\endkeep-replay.exe"
```

### Test and package

In the same shell, run the Python regression tests against the executable,
build the platform-specific wheel and create the standalone recovery bundle.

```sh
uv run --no-sync pytest
uv run --no-sync python -m build --wheel
uv run --no-sync python tools/build_offline.py --output build/endkeep-offline.py --native-bundle build/native-bundle
```

Test the wheel and offline archive in a clean environment without Amulet.
See the [release workflow](.github/workflows/release.yml) for the platform
checks and Linux wheel repair step.
