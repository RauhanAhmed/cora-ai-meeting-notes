#!/usr/bin/env bash
# Build "Cora Lite" for this Mac's chip: the app of scripts/build-app.sh under another name, bundle id
# (ai.cora.lite), port (8775) and data, to try or test beside an installed Cora.
#
#   scripts/build-tauri.sh             Cora Lite
#   scripts/build-tauri.sh --test      with the whole-app test's way in (src-tauri/src/test_door.rs)
#   scripts/build-tauri.sh --release   Cora itself: the same as scripts/build-app.sh
#
# Needs what build-app.sh leaves in build/<arch>: run that once first, or point CORA_BUILD_DIR at it.
set -euo pipefail
cd "$(dirname "$0")/.."
NAME="Cora Lite"; ID=ai.cora.lite; FEATURES=tauri/custom-protocol; OUT=dist/tauri
case "${1:-}" in
  "") ;;
  --release) shift; exec ./scripts/build-app.sh "$@" ;;
  --test) FEATURES="$FEATURES,test-door"; OUT=dist/tauri-test ;;
  *) echo "unknown option: $1" >&2; exit 1 ;;
esac
MACH="$(uname -m)"; ARCH="$([[ "$MACH" == arm64 ]] && echo arm64 || echo x64)"
BUILD="${CORA_BUILD_DIR:-build}/$ARCH"
[[ -x "$BUILD/python-runtime/bin/python3" && -x "$BUILD/ffmpeg/bin/ffmpeg" ]] || { echo "no Python runtime or ffmpeg in $BUILD: run scripts/build-app.sh first" >&2; exit 1; }
VERSION="$(node -p "require('./package.json').version")"
MIN_OS="$(node -p "require('./package.json').build.mac.extendInfo.LSMinimumSystemVersion")"
say() { printf '\033[1m==> %s\033[0m\n' "$*"; }

say "Building helpers and shell ($MACH)"
make -B -j4 build-native SWIFT_ARCH="$MACH" >/dev/null
source scripts/lib/tauri-shell.sh
APP="$OUT/$NAME.app"; IN="$APP/Contents"
tauri_assemble "$APP" "$NAME" "$ID" "$FEATURES" "$MACH" "$BUILD" "$VERSION" "$MIN_OS"
node src/build-info.js "$PWD/$IN/Resources" "$VERSION" "$(git rev-parse --short HEAD)" public

say "Signing"
KC="$HOME/.cora-signing/cora-signing.keychain-db"; SIGN=(--sign -)
if [[ -f "$KC" ]]; then
  security unlock-keychain -p "$(cat "$HOME/.cora-signing/keychain-password")" "$KC"
  HASH="$(security find-identity -p codesigning "$KC" | awk '$1 == "1)" {print $2; exit}')"
  SIGN=(--keychain "$KC" --sign "$HASH")
fi
PY="$PWD/$IN/Resources/python-runtime"
"$PY/bin/python3" -E -m compileall -q --invalidation-mode unchecked-hash "$PY/lib/python3.11/encodings" \
  "$PY/lib/python3.11/site-packages/sitecustomize.py" "$PY/lib/python3.11/site-packages/_distutils_hack"
find "$IN/Resources" -type f \( -name "*.so" -o -name "*.dylib" -o -perm -u+x \) -print0 | while IFS= read -r -d '' f; do
  if file -b "$f" | grep -q "Mach-O"; then codesign --force "${SIGN[@]}" "$f" 2>/dev/null || true; fi
done
codesign --force "${SIGN[@]}" "$APP"
# Use the bundled Python as the app does, then check that it left the signature alone.
env -u PYTHONDONTWRITEBYTECODE -u PYTHONPYCACHEPREFIX "$PY/bin/python3" -c "import json, numpy, mcp, sqlite3"
codesign --verify --deep --strict "$APP"
du -sh "$APP"
