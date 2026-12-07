# Contributing

Bug reports, fixes and documentation improvements are welcome.

EndKeep requires Endstone 0.11 and Python 3.12–3.15.
To work on the project:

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
on a disposable repository; see [Release checks](docs/manual-validation.md).

For bugs, use [GitHub Issues](https://github.com/ReallocAll/endkeep/issues).
For security reports, see [SECURITY.md](SECURITY.md).

The dev-only Amulet reference package contains version metadata rejected by
some `uv lock` versions. Use `uv pip install` as above for development.


Build the native engine with `tools/native_engine/CMakeLists.txt` and the pinned
dependencies in `.github/actions/native-engine/action.yml`. Set
`ENDKEEP_NATIVE_REPLAY` to the resulting executable when running tests.
The regular wheel build requires `ENDKEEP_NATIVE_BUNDLE` to point at the
installed engine bundle (including its dependency notices). Use
`python -m build --wheel`; the wheel is platform-specific, but not tied to a
Python minor version. Editable development installs retain the reference path.
