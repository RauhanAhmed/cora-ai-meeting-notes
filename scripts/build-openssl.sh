#!/usr/bin/env bash
# Static OpenSSL for the bundled Python's `cryptography` on Intel Macs.
#
# cryptography publishes no Intel macOS wheel since 49.0, and the last one that
# had it (48.0.1) has known vulnerabilities, so build-app.sh compiles the locked
# version against this. Static: a Homebrew OpenSSL would work on the build Mac
# and fail everywhere else with "No module named '_rust'".
# Output: build/x64/openssl/{include,lib}. Re-running is a no-op once built.
set -euo pipefail
cd "$(dirname "$0")/.."

VERSION="3.5.10"
SHA256="809c73022dfbda5dc7c6c6908cb838d59cbbace61c02f4e6b5cbf0b3c456ca03"
URL="https://github.com/openssl/openssl/releases/download/openssl-3.5.10/openssl-3.5.10.tar.gz"
SRC_DIR="build/openssl-src"
OUT="$PWD/build/x64/openssl"
TARBALL="$SRC_DIR/openssl-$VERSION.tar.gz"

if [[ -f "$OUT/lib/libcrypto.a" && "$(cat "$OUT/VERSION" 2>/dev/null)" == "$VERSION" ]]; then
  echo "OpenSSL $VERSION already built in $OUT"
  exit 0
fi
mkdir -p "$SRC_DIR"
[[ -f "$TARBALL" ]] || curl -fsSL --proto '=https' --tlsv1.2 -o "$TARBALL" "$URL"
actual="$(shasum -a 256 "$TARBALL" | awk '{print $1}')"
[[ "$actual" == "$SHA256" ]] || { echo "checksum mismatch for $TARBALL: $actual" >&2; rm -f "$TARBALL"; exit 1; }

work="$SRC_DIR/openssl-$VERSION"
rm -rf "$work" "$OUT"
tar -xzf "$TARBALL" -C "$SRC_DIR"
(
  cd "$work"
  ./Configure darwin64-x86_64-cc no-shared no-tests no-apps no-docs no-module \
    --prefix="$OUT" --libdir=lib --openssldir=/private/etc/ssl -mmacosx-version-min=14.0 >/dev/null
  make -j"$(sysctl -n hw.ncpu)" >/dev/null 2>&1
  make install_dev >/dev/null
)
rm -rf "$work"
echo "$VERSION" > "$OUT/VERSION"
echo "built OpenSSL $VERSION in $OUT"
