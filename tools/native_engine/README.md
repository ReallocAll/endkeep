# Native data engine

The engine is built as an independent C++20 executable. It uses the pinned
Bedrock-compatible LevelDB engine, libdeflate, ISA-L, Zstandard and OpenSSL
SHA-256. Python owns scheduling, repository transactions and durable object
publication. The native executable does not write repository manifests or HEAD.

Linux distribution builds use the manylinux 2.28 image and its toolchain,
with baseline x86-64 flags, ELF version checks and auditwheel validation
against the supported manylinux 2.34 policy. Build instructions for both supported platforms are in
[the native-engine CI action](../../.github/actions/native-engine/action.yml).
Use `ENDKEEP_LEVELDB_SOURCE` only with the pinned upstream source and
`leveldb-native.patch` already applied. Set `ENDKEEP_ISAL_PREFIX` to the
static ISA-L installation and `ENDKEEP_OPENSSL_LICENSE` to the actual
OpenSSL dependency license notice to install a distributable bundle.

Run CTest for native codec contracts, and set `ENDKEEP_NATIVE_REPLAY` to
the executable when running the Python regression suite. The tests use
the legacy Python implementation as an independent reference. Repository
schema 1 and canonical state/object hashes remain unchanged.
