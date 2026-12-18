#!/usr/bin/env bash
# Run inside quay.io/pypa/manylinux_2_28_x86_64 at the repository root.
set -euo pipefail
# AlmaLinux 8 uses the original x86-64 baseline. Keep the manylinux
# toolchain (including its backwards-compatible libstdc++ linkage).
export CC=gcc CXX=g++
export CFLAGS="-march=x86-64 -mtune=generic"
export CXXFLAGS="$CFLAGS"
dnf install -y nasm perl-core ninja-build
gcc --version
g++ --version
if [[ "${ENDKEEP_DEPS_CACHED:-false}" != true ]]; then
  mkdir -p build/isa-l-prefix/{include,lib}
  git clone https://github.com/intel/isa-l.git build/isa-l
  git -C build/isa-l checkout c387163fcbca62701d646149564c550c78a4f985
  make -C build/isa-l -f Makefile.unx -j2 lib
  cp build/isa-l/include/igzip_lib.h build/isa-l-prefix/include/
  cp build/isa-l/bin/isa-l.a build/isa-l-prefix/lib/libisal.a
  cp build/isa-l/LICENSE build/isa-l-prefix/

  # A pinned upstream static crypto library avoids depending on the runner's
  # OpenSSL, optional distro-specific providers or libz.
  curl --fail --location --retry 3 -o build/openssl.tar.gz \
    https://github.com/openssl/openssl/releases/download/openssl-3.5.9/openssl-3.5.9.tar.gz
  echo '603f5602e2eef00d77fbd429d34dcd5822bb301757a1bc9cdb24c670f1eb859a  build/openssl.tar.gz' | sha256sum -c -
  tar -xzf build/openssl.tar.gz -C build
  (
    cd build/openssl-3.5.9
    ./Configure linux-x86_64 --prefix="$PWD/../openssl-prefix" --libdir=lib no-shared no-module no-tests no-zlib
    make -j2 build_libs
    make install_dev
  )
  cp build/openssl-3.5.9/LICENSE.txt build/openssl-prefix/LICENSE.txt
fi
cmake -S tools/native_engine -B build/native-ci -G Ninja -DCMAKE_BUILD_TYPE=Release \
  -DENDKEEP_ISAL_PREFIX="$PWD/build/isa-l-prefix" \
  -DOPENSSL_ROOT_DIR="$PWD/build/openssl-prefix" \
  -DENDKEEP_OPENSSL_LICENSE="$PWD/build/openssl-prefix/LICENSE.txt"
cmake --build build/native-ci --parallel 2
ctest --test-dir build/native-ci --output-on-failure
cmake --install build/native-ci --component endkeep-native --prefix "$PWD/build/native-bundle"
binary=build/native-bundle/bin/endkeep-replay
ldd "$binary"
readelf -n "$binary"
if readelf -n "$binary" | grep -E "x86 ISA needed:.*x86-64-v[234]"; then
    echo "Native executable exceeds the original x86-64 ISA" >&2
    exit 1
fi
# Fail if the binary actually exceeds the supported system baseline.
versions=$(readelf --version-info "$binary" | grep -oE 'GLIBC_[0-9]+\.[0-9]+' | sort -Vu)
printf '%s\n' "$versions"
if [[ "$(printf '%s\n' GLIBC_2.34 "$versions" | sort -V | tail -1)" != GLIBC_2.34 ]]; then
    echo "Native executable exceeds glibc 2.34" >&2
    exit 1
fi
if readelf -d "$binary" | grep -E 'NEEDED.*(libz\.so|libcrypto\.so)'; then
    exit 1
fi
