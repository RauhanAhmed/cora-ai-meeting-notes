#!/usr/bin/env bash
# Build the Tauri app bundle for this Mac's chip: the same code, helpers, Python runtime and
# signing identity as scripts/build-app.sh, in a Rust shell instead of Electron.
#
#   scripts/build-tauri.sh             "Cora Lite" (ai.cora.lite, port 8775, own data), to try beside Cora
#   scripts/build-tauri.sh --release   Cora itself: same name, bundle id, port and data as the Electron app,
#                                      and its download (.dmg, .sha256) under the names the updater looks for
#   scripts/build-tauri.sh --test      Cora Lite with the whole-app test's way in (src-tauri/src/test_door.rs)
#
# Needs what build-app.sh leaves in build/<arch>: run that once first, or point CORA_BUILD_DIR at it.
set -euo pipefail
cd "$(dirname "$0")/.."
NAME="Cora Lite"; ID=ai.cora.lite; FEATURES=tauri/custom-protocol; OUT=dist/tauri
case "${1:-}" in
  "") ;;
  --release) NAME="Cora AI Meeting Notes"; ID=ai.cora.desktop ;;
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
(cd src-tauri && TAURI_CONFIG="{\"identifier\":\"$ID\",\"productName\":\"$NAME\",\"version\":\"$VERSION\"}" MACOSX_DEPLOYMENT_TARGET="$MIN_OS" \
  cargo build --release --locked --features "$FEATURES")

say "Assembling $NAME.app"
APP="$OUT/$NAME.app"; IN="$APP/Contents"; CODE="$IN/Resources/app"
rm -rf "$APP"
mkdir -p "$IN/MacOS" "$CODE/src-tauri" "$IN/Resources/ffmpeg"
cp src-tauri/target/release/cora-shell "$IN/MacOS/$NAME"
cp src/icon.icns "$IN/Resources/icon.icns"
rsync -a --exclude __pycache__ --exclude '*.pyc' src python plugins capture bin package.json config.example.json "$CODE/"
cp -R src-tauri/js "$CODE/src-tauri/js"
cp -cR "$BUILD/python-runtime" "$IN/Resources/" 2>/dev/null || cp -R "$BUILD/python-runtime" "$IN/Resources/"
cp -R "$BUILD/ffmpeg/bin" "$IN/Resources/ffmpeg/bin"
cp src-tauri/Info.plist "$IN/Info.plist"
set_plist() { /usr/libexec/PlistBuddy -c "Add :$1 $2 $3" "$IN/Info.plist"; }
set_plist CFBundleIdentifier string "$ID"; set_plist CFBundleName string "$NAME"; set_plist CFBundleExecutable string "$NAME"
set_plist CFBundlePackageType string APPL; set_plist CFBundleIconFile string icon; set_plist CFBundleVersion string "$VERSION"
set_plist CFBundleShortVersionString string "$VERSION"; set_plist NSHighResolutionCapable bool true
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
[[ "$ID" == ai.cora.desktop ]] || exit 0

say "Creating DMG"
DMG="$OUT/Cora-AI-Meeting-Notes-$VERSION-$([[ "$ARCH" == arm64 ]] && echo arm64.dmg || echo x86_64.DMG)"   # as scripts/build-app.sh
rm -f "$DMG" "$DMG.sha256"
STAGE="$(mktemp -d)"; trap 'rm -rf "$STAGE"' EXIT
cp -cR "$APP" "$STAGE/" 2>/dev/null || cp -R "$APP" "$STAGE/"
ln -s /Applications "$STAGE/Applications"
hdiutil create -quiet -volname "$NAME" -srcfolder "$STAGE" -ov -format UDZO "$DMG"
(cd "$OUT" && shasum -a 256 "$(basename "$DMG")" | tee "$(basename "$DMG").sha256")
du -sh "$DMG"
