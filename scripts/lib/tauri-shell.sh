# The Tauri shell and its .app around the shared code, helpers, Python runtime and ffmpeg.
# Sourced by scripts/build-app.sh (Cora itself) and scripts/build-tauri.sh (Cora Lite, for tests).
#
#   tauri_assemble APP NAME BUNDLE_ID FEATURES MACH RUNTIME_DIR VERSION MIN_OS
#
# MACH is arm64 or x86_64; RUNTIME_DIR holds python-runtime/ and ffmpeg/. Signing is the caller's.
tauri_assemble() {
  local app="$1" name="$2" id="$3" features="$4" mach="$5" parts="$6" version="$7" min_os="$8"
  local triple="${mach/arm64/aarch64}-apple-darwin" out=src-tauri/target/release target=()
  command -v cargo >/dev/null || { echo "building the app needs Rust: https://rustup.rs (or run: make setup)" >&2; return 1; }
  if [[ "$(rustc -vV | awk '/^host:/{print $2}')" != "$triple" ]]; then   # the other chip
    [[ -d "$(rustc --print sysroot)/lib/rustlib/$triple" ]] || rustup target add "$triple" \
      || { echo "building for $mach here needs rustup (https://rustup.rs), then: rustup target add $triple" >&2; return 1; }
    target=(--target "$triple"); out="src-tauri/target/$triple/release"
  fi
  (cd src-tauri && TAURI_CONFIG="{\"identifier\":\"$id\",\"productName\":\"$name\",\"version\":\"$version\"}" MACOSX_DEPLOYMENT_TARGET="$min_os" \
    cargo build --release --locked --features "$features" ${target[@]+"${target[@]}"}) || return 1
  [[ "$(lipo -archs "$out/cora-shell")" == "$mach" ]] || { echo "the shell is not a $mach build" >&2; return 1; }

  local in="$app/Contents" code="$app/Contents/Resources/app"
  rm -rf "$app"
  mkdir -p "$in/MacOS" "$code/src-tauri" "$in/Resources/ffmpeg"
  cp "$out/cora-shell" "$in/MacOS/$name"
  cp src/icon.icns "$in/Resources/icon.icns"
  rsync -a --exclude __pycache__ --exclude '*.pyc' src python plugins capture bin package.json config.example.json "$code/"
  cp -R src-tauri/js "$code/src-tauri/js"
  cp -cR "$parts/python-runtime" "$in/Resources/" 2>/dev/null || cp -R "$parts/python-runtime" "$in/Resources/"
  cp -R "$parts/ffmpeg/bin" "$in/Resources/ffmpeg/bin"
  cp src-tauri/Info.plist "$in/Info.plist"
  local entry
  for entry in "CFBundleIdentifier string $id" "CFBundleName string $name" "CFBundleExecutable string $name" "CFBundlePackageType string APPL" \
    "CFBundleIconFile string icon" "CFBundleVersion string $version" "CFBundleShortVersionString string $version" "NSHighResolutionCapable bool true"; do
    /usr/libexec/PlistBuddy -c "Add :$entry" "$in/Info.plist"
  done
}
