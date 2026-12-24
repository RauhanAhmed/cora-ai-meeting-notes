#!/usr/bin/env bash
# Build a self-contained Cora AI Meeting Notes.app + .dmg for one chip.
#
# The app ships its own relocatable CPython (uv-managed python-build-standalone)
# with the locked dependencies, so users need neither a clone nor a venv.
# Models are downloaded from Hugging Face on first use; ffmpeg comes from
# Homebrew (onboarding checks for it).
#
# Signing: the persistent self-signed identity from scripts/signing-setup.sh,
# so macOS permission grants survive updates; ad-hoc (with a warning) if it
# hasn't been set up. Not notarized (no Apple Developer ID) — see docs/INSTALL.md.
#
# The app is a small Rust shell (Tauri, src-tauri/) around the code in src/ and python/.
#
# Options:  --arch arm64|x64  chip to build for (default: this Mac's). An Apple
#                    Silicon Mac builds and checks both. An Intel Mac can put the
#                    arm64 app together but not start it, so try that one on an
#                    Apple Silicon Mac before anyone gets it. `make release` builds both.
#           --electron  build the Electron shell instead (dist/electron/)
#           --team   new installs default to the Processing mode recommended for
#                    their Mac (processing.recommend: Local on 16 GB+, Cloud below;
#                    only Cloud users paste the team's Gemini key). A team build
#                    must carry the beta receiver (see "Beta receiver" below) or
#                    the build stops before doing any work.
#           --no-telemetry  with --team: build without the receiver on purpose
#                    (a local test build that must never send). Never publish one.
set -euo pipefail
# In a Terminal running under Rosetta, start again as this Mac's own chip.
[[ "$(sysctl -n sysctl.proc_translated 2>/dev/null)" != 1 ]] || exec arch -arm64 /bin/bash "$0" "$@"
cd "$(dirname "$0")/.."

TEAM=0
NO_TELEMETRY=0
ARCH=""
SHELL_KIND=tauri
while [[ $# -gt 0 ]]; do
  arg="$1"; shift
  case "$arg" in
    --arch) [[ $# -gt 0 ]] || { echo "--arch needs arm64 or x64" >&2; exit 1; }; ARCH="$1"; shift ;;
    --team) TEAM=1 ;;
    --electron) SHELL_KIND=electron ;;
    --no-telemetry) NO_TELEMETRY=1 ;;
    *) echo "unknown option: $arg" >&2; exit 1 ;;
  esac
done

HOST="$(uname -m)"
[[ -n "$ARCH" ]] || ARCH="$([[ "$HOST" == arm64 ]] && echo arm64 || echo x64)"
# The Intel download ends in .DMG: Cora 1.0.1 and older install the first asset
# ending in lowercase ".dmg" whatever its chip, so an Intel ".dmg" could replace
# an Apple Silicon app. macOS opens both the same way.
case "$ARCH" in
  arm64) MACH=arm64;  PACKED=dist/mac-arm64; DMG_SUFFIX=arm64.dmg;  LOCAL_ML="mlx.core, mlx_whisper, mlx_lm, transcribe_cpp" ;;
  x64)   MACH=x86_64; PACKED=dist/mac;       DMG_SUFFIX=x86_64.DMG; LOCAL_ML="transcribe_cpp, llama_cpp" ;;
  *) echo "unknown architecture: $ARCH (arm64 or x64)" >&2; exit 1 ;;
esac
RUNS=1   # whether this Mac can start what it builds
if [[ "$HOST" != "$MACH" && "$MACH" == arm64 ]]; then
  RUNS=0
  [[ -x "${CORA_BUILD_DIR:-build}/x64/python-runtime/bin/python3" ]] || { echo "build this Mac's own app first: its Python prepares the Apple Silicon one" >&2; exit 1; }
elif [[ "$HOST" != "$MACH" ]]; then
  arch -x86_64 /usr/bin/true 2>/dev/null || { echo "building for Intel needs Rosetta: softwareupdate --install-rosetta" >&2; exit 1; }
fi

# Beta receiver: a Team build must carry it, or its testers are invisible
# (0.4.4, Nov 2026: a --team copy built without it queued 120 Usage events that
# could never leave the Mac). The URL and token come from CORA_BETA_RECEIVER_URL
# / CORA_BETA_TOKEN in this shell, else from the release Mac's file
# $CORA_BETA_ENV_FILE (default ~/.cora-signing/beta-receiver.env, chmod 600,
# never in the repo). A --team build without them stops here, before the slow
# steps. A public build never carries them: its DMG is public.
source scripts/lib/beta-receiver.sh
BETA_ENV_FILE="${CORA_BETA_ENV_FILE:-$HOME/.cora-signing/beta-receiver.env}"
if [[ $NO_TELEMETRY -eq 1 ]]; then
  [[ $TEAM -eq 1 ]] || { echo "--no-telemetry only goes with --team" >&2; exit 1; }
  unset CORA_BETA_RECEIVER_URL CORA_BETA_TOKEN
elif [[ $TEAM -eq 1 ]]; then
  beta_receiver_load "$BETA_ENV_FILE"
  PROBLEM="$(beta_receiver_problem)"
  if [[ -n "$PROBLEM" ]]; then
    cat >&2 <<MSG
error: a Team build needs the beta receiver: $PROBLEM.
       Set CORA_BETA_RECEIVER_URL and CORA_BETA_TOKEN, or put them in
       $BETA_ENV_FILE (KEY=value lines, chmod 600).
       Teammates install the published release (docs/TEAM_SETUP.md step 1); they never build their own.
       For a local copy that must not send, pass --team --no-telemetry.
MSG
    exit 1
  fi
else
  unset CORA_BETA_RECEIVER_URL CORA_BETA_TOKEN
fi

VERSION="$(node -p "require('./package.json').version")"
PRODUCT="Cora AI Meeting Notes"
BUILD="${CORA_BUILD_DIR:-build}"
RUNTIME="$BUILD/$ARCH/python-runtime"
SIGN_KC="$HOME/.cora-signing/cora-signing.keychain-db"
say() { printf '\033[1m==> %s\033[0m\n' "$*"; }

SIGN_ARGS=(--sign -)
if [[ -f "$SIGN_KC" ]]; then
  security unlock-keychain -p "$(cat "$HOME/.cora-signing/keychain-password")" "$SIGN_KC"
  SIGN_HASH="$(security find-identity -p codesigning "$SIGN_KC" | awk '$1 == "1)" {print $2; exit}')"
  [[ -n "$SIGN_HASH" ]] || { echo "no code-signing identity in $SIGN_KC" >&2; exit 1; }
  SIGN_ARGS=(--keychain "$SIGN_KC" --sign "$SIGN_HASH")
else
  printf '\033[33mwarning:\033[0m no signing identity (run scripts/signing-setup.sh); ad-hoc signing,\n' >&2
  printf '         so users will have to re-grant macOS permissions after this update.\n' >&2
fi

say "Building native helpers ($MACH)"
make -B -j4 build-native SWIFT_ARCH="$MACH"  # -B: helpers left by a build for the other chip look up to date
# Each helper must load on the oldest macOS the app claims (LSMinimumSystemVersion):
# a helper linked without a deployment target aborts at load on an older macOS
# with dyld "Symbol not found" (0.4.0 on the first teammate's Mac).
MIN_OS="$(node -p "require('./package.json').build.mac.extendInfo.LSMinimumSystemVersion")"
for helper in capture/dual-capture capture/live-engine capture/mic-watch capture/speaker-watch bin/mac-ocr; do
  minos="$(otool -l "$helper" | awk '/LC_BUILD_VERSION/{f=1} f && /minos/{print $2; exit}')"
  [[ "$(lipo -archs "$helper")" == "$MACH" ]] || { echo "$helper is not a $MACH build" >&2; exit 1; }
  [[ "$minos" == "$MIN_OS" ]] || { echo "$helper is built for macOS $minos, not $MIN_OS (see Makefile MACOS_MIN)" >&2; exit 1; }
done

say "Building bundled ffmpeg"
[[ "$(cat "$BUILD/$ARCH/ffmpeg/VERSION" 2>/dev/null)" == "$(sed -n 's/^VERSION="\(.*\)"/\1/p' scripts/build-ffmpeg.sh)" ]] || ./scripts/build-ffmpeg.sh "$ARCH"

say "Preparing bundled Python runtime"
REQ="$BUILD/$ARCH/requirements.txt"
mkdir -p "$BUILD/$ARCH"
uv export --frozen --no-dev --no-hashes --no-emit-project --extra cloud -o "$REQ.next" >/dev/null   # markers keep it one list for both chips
# uv writes its own command line into the header; compare only the packages.
if [[ -x "$RUNTIME/bin/python3" ]] && diff -q <(grep -v '^ *#' "$REQ.next") <(grep -v '^ *#' "$REQ" 2>/dev/null) >/dev/null; then
  echo "dependencies unchanged — reusing $RUNTIME"
  rm "$REQ.next"
else
  PYVER="cpython-3.11-macos-$([[ "$MACH" == arm64 ]] && echo aarch64 || echo x86_64)-none"
  uv python install "$PYVER" >/dev/null
  if [[ $RUNS -eq 1 ]]; then
    PY="$(uv python find --python-preference only-managed "$PYVER")"
    PYROOT="$(cd "$(dirname "$PY")/.." && pwd -P)"
  else   # uv finds an interpreter by starting it, which this Mac cannot
    PYROOT="$(ls -d "$(uv python dir)"/cpython-3.11.*-macos-aarch64-none | sort -V | tail -1)"
  fi
  rm -rf "$RUNTIME" "$REQ"
  cp -R "$PYROOT" "$RUNTIME"
  # Prebuilt wheels only: a source build links this Mac's Homebrew libraries.
  # Three are compiled here for Intel, to need nothing outside the app:
  # cryptography (scripts/build-openssl.sh), llama-cpp-python (neither has a wheel)
  # and transcribe-cpp-native, whose wheel lacks AVX2 and is several times slower.
  # Every Intel Mac that runs macOS 14 has AVX2, so this is not tuned to this one.
  PIP=(uv pip install --python "$RUNTIME/bin/python3" --break-system-packages --no-cache --quiet --only-binary :all:)
  if [[ "$ARCH" == x64 ]]; then
    ./scripts/build-openssl.sh
    rustup target add x86_64-apple-darwin >/dev/null 2>&1 || true
    OPENSSL_DIR="$PWD/build/x64/openssl" OPENSSL_STATIC=1 OPENSSL_NO_VENDOR=1 MACOSX_DEPLOYMENT_TARGET=14.0 \
      CARGO_BUILD_TARGET=x86_64-apple-darwin \
      CMAKE_ARGS="-DCMAKE_OSX_ARCHITECTURES=x86_64 -DGGML_NATIVE=OFF -DGGML_AVX=ON -DGGML_AVX2=ON -DGGML_FMA=ON -DGGML_F16C=ON -DGGML_BMI2=ON -DGGML_METAL=OFF -DGGML_OPENMP=OFF -DLLAMA_OPENSSL=OFF" \
      "${PIP[@]}" --no-binary cryptography --no-binary llama-cpp-python --no-binary transcribe-cpp-native -r "$REQ.next"
  elif [[ $RUNS -eq 1 ]]; then
    "${PIP[@]}" -r "$REQ.next"
  else   # the same locked wheels, chosen for the other chip
    MACOSX_DEPLOYMENT_TARGET=14.0 uv pip install --python "$BUILD/x64/python-runtime/bin/python3" --python-platform aarch64-apple-darwin \
      --target "$RUNTIME/lib/python3.11/site-packages" --no-cache --quiet --only-binary :all: -r "$REQ.next"
  fi
  find "$RUNTIME" -name "__pycache__" -type d -prune -exec rm -rf {} +
  rm -rf "$RUNTIME"/lib/python3.11/{test,idlelib,tkinter,turtledemo} "$RUNTIME"/lib/python3.11/site-packages/*/tests
  # Python must never write its caches into the signed app: that breaks the
  # signature macOS ties the permissions to. sitecustomize sends them elsewhere
  # (the few modules loaded before it are compiled just before signing).
  cat > "$RUNTIME/lib/python3.11/site-packages/sitecustomize.py" <<'PY'
import os
import sys

if not sys.flags.ignore_environment and not os.environ.get("PYTHONPYCACHEPREFIX"):
    sys.pycache_prefix = os.path.expanduser("~/Library/Caches/ai.cora.desktop/python")
PY
  mv "$REQ.next" "$REQ"  # last, so a failed install is never reused
fi
# Leave out what the app never loads. llama-cpp-python installs its libraries
# twice (site-packages/lib beside its own llama_cpp/lib) and wheels cannot hold
# links, so each library is there three times over.
SITE="$RUNTIME/lib/python3.11/site-packages"
if [[ -d "$SITE/llama_cpp/lib" ]]; then
  for lib in "$SITE"/llama_cpp/lib/*.dylib; do rm -f "$SITE/lib/$(basename "$lib")"; done
  for lib in "$SITE"/llama_cpp/lib/*.1.dylib; do
    for copy in "${lib%.1.dylib}.dylib" "${lib%.dylib}.0.0.dylib"; do
      [[ -L "$copy" || ! -f "$copy" ]] || ! cmp -s "$lib" "$copy" || ln -sf "$(basename "$lib")" "$copy"
    done
  done
fi
# PyTorch and what only it needs (0.6 GB, Apple Silicon): mlx-whisper lists it for one file that converts
# weights (torch_whisper.py), which nothing loads. The import check below runs without it.
rm -rf "$SITE"/{torch,torchgen,functorch,sympy,networkx,mpmath} "$SITE"/{torch,sympy,networkx,mpmath}-*.dist-info
rm -rf "$SITE"/pip "$SITE"/pip-*.dist-info "$RUNTIME/lib/python3.11/ensurepip" \
  "$RUNTIME"/lib/{tcl,tk,itcl,thread}[0-9]* "$RUNTIME"/lib/libtcl* "$RUNTIME"/lib/libtk* "$RUNTIME"/lib/python3.11/lib-dynload/_tkinter*
FOREIGN="$(find "$RUNTIME" -type f \( -name '*.so' -o -name '*.dylib' -o -name 'python3.11' \) -print0 | while IFS= read -r -d '' f; do
  lipo -archs "$f" 2>/dev/null | grep -qw "$MACH" || echo "$f"; done)"
[[ -z "$FOREIGN" ]] || { echo "not built for $MACH:" >&2; echo "$FOREIGN" >&2; exit 1; }
if [[ $RUNS -eq 1 ]]; then "$RUNTIME/bin/python3" -c "import $LOCAL_ML, huggingface_hub, numpy, requests, mcp, google.genai, cryptography.hazmat.bindings._rust; print('runtime imports OK')"
else
  for part in mlx mlx_whisper mlx_lm transcribe_cpp numpy requests mcp google/genai cryptography; do
    [[ -d "$SITE/$part" ]] || { echo "the Apple Silicon runtime lacks $part" >&2; exit 1; }
  done
  echo "runtime complete for $MACH; its imports can only be tried on an Apple Silicon Mac"
fi
# Nothing in the runtime may need a library that only this Mac has.
STRAY="$(find "$RUNTIME" -type f \( -name '*.so' -o -name '*.dylib' \) -print0 | while IFS= read -r -d '' f; do
  otool -L "$f" | tail -n +3 | awk '{print $1}' | grep -E '^/(opt|usr/local)/' | sed "s#^#$f needs #" || true; done)"
[[ -z "$STRAY" ]] || { echo "the bundled runtime links libraries outside the app:" >&2; echo "$STRAY" >&2; exit 1; }

say "Packaging the app"
if [[ $SHELL_KIND == tauri ]]; then
  APP="dist/tauri/$ARCH/$PRODUCT.app"; CODE="$APP/Contents/Resources/app"; DIST=dist
  source scripts/lib/tauri-shell.sh
  tauri_assemble "$APP" "$PRODUCT" ai.cora.desktop tauri/custom-protocol "$MACH" "$BUILD/$ARCH" "$VERSION" "$MIN_OS"
else
rm -rf "$PACKED"  # not all of dist/: it may hold the other chip's download
CSC_IDENTITY_AUTO_DISCOVERY=false npx --no-install electron-builder --mac dir "--$ARCH" -c.mac.identity=null >/dev/null
APP="$PACKED/$PRODUCT.app"; CODE="$APP/Contents/Resources/app.asar.unpacked"; DIST=dist/electron
[[ -d "$APP" ]] || { echo "electron-builder did not produce $APP"; exit 1; }
fi
mkdir -p "$DIST"

if [[ $TEAM -eq 1 ]]; then
  say "Team build: new installs default to the mode recommended for their Mac"
  CFG="$PWD/$CODE/config.example.json"
  [[ -f "$CFG" ]] || { echo "missing $CFG"; exit 1; }
  node -e 'const f=process.argv[1],c=require(f);c.default_processing_mode="recommended";require("fs").writeFileSync(f,JSON.stringify(c,null,2)+"\n")' "$CFG"
fi

say "Stamping build-info.json"
# Version, commit and variant for the Python server (src/build-info.js reads it
# at launch). Receiver URL and token come from CORA_BETA_RECEIVER_URL and
# CORA_BETA_TOKEN in this shell; unset means the build never sends telemetry.
# Written into the bundle only, never into the repo.
VARIANT=public; [[ $TEAM -eq 1 ]] && VARIANT=team
COMMIT="$(git rev-parse --short HEAD 2>/dev/null || true)"
node src/build-info.js "$PWD/$APP/Contents/Resources" "$VERSION" "$COMMIT" "$VARIANT"
# Read back what the app will read at launch.
beta_receiver_check_stamped "$PWD/$APP/Contents/Resources/build-info.json" \
  "$([[ $TEAM -eq 1 && $NO_TELEMETRY -eq 0 ]] && echo required || echo absent)"
if [[ $NO_TELEMETRY -eq 1 ]]; then
  printf '\033[33mwarning:\033[0m --no-telemetry: this --team copy never sends. Do not publish it.\n' >&2
elif [[ $TEAM -eq 1 ]]; then
  echo "beta receiver: stamped"
fi

say "Signing"
APP_PY="$PWD/$APP/Contents/Resources/python-runtime"
# -E: sitecustomize would send these caches out of the app too.
APP_RUN="$APP_PY/bin/python3"; [[ $RUNS -eq 1 ]] || APP_RUN="$BUILD/x64/python-runtime/bin/python3"   # the same Python 3.11
"$APP_RUN" -E -m compileall -q --invalidation-mode unchecked-hash "$APP_PY/lib/python3.11/encodings" \
  "$APP_PY/lib/python3.11/site-packages/sitecustomize.py" "$APP_PY/lib/python3.11/site-packages/_distutils_hack"
# Sign nested Mach-O files first (bundled Python, ffmpeg and helpers), then the app.
find "$APP/Contents/Resources" -type f \( -name "*.so" -o -name "*.dylib" -o -perm -u+x \) -print0 \
  | while IFS= read -r -d '' f; do
      if file -b "$f" | grep -q "Mach-O"; then codesign --force "${SIGN_ARGS[@]}" "$f" 2>/dev/null || true; fi
    done
codesign --force --deep "${SIGN_ARGS[@]}" "$APP"
# Use the bundled Python as the app does, then check that it left the signature alone.
[[ $RUNS -eq 0 ]] || env -u PYTHONDONTWRITEBYTECODE -u PYTHONPYCACHEPREFIX "$APP_PY/bin/python3" -c "import json, numpy, mcp, sqlite3"
codesign --verify --deep --strict "$APP"
codesign -dr - "$APP" 2>&1 | grep designated

say "Creating DMG"
DMG="$DIST/Cora-AI-Meeting-Notes-$VERSION-$DMG_SUFFIX"
rm -f "$DMG" "$DMG.sha256"  # a leftover "….dmg" would keep its lowercase name, and the updater asks for the exact one
STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT
cp -cR "$APP" "$STAGE/" 2>/dev/null || cp -R "$APP" "$STAGE/"
ln -s /Applications "$STAGE/Applications"
hdiutil create -quiet -volname "$PRODUCT" -srcfolder "$STAGE" -ov -format UDZO "$DMG"
(cd "$DIST" && shasum -a 256 "$(basename "$DMG")" | tee "$(basename "$DMG").sha256")
du -sh "$APP" "$DMG"
[[ $RUNS -eq 1 ]] || echo "This Mac cannot start an Apple Silicon app: try this one on an M-series Mac before giving it to anyone."
