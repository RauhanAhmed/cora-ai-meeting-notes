#!/usr/bin/env bash
# Build both downloads of one release: Apple Silicon and Intel. Always publish
# them together: an Intel Mac is only offered an update that has its own file.
# Needs an Apple Silicon Mac with Rosetta. Options go to build-app.sh (--team ...).
set -euo pipefail
# In a Terminal running under Rosetta, start again as this Mac's own chip.
[[ "$(sysctl -n sysctl.proc_translated 2>/dev/null)" != 1 ]] || exec arch -arm64 /bin/bash "$0" "$@"
cd "$(dirname "$0")/.."
[[ "$(uname -m)" == arm64 ]] || { echo "make release needs an Apple Silicon Mac (it builds Intel through Rosetta)" >&2; exit 1; }
V="$(node -p "require('./package.json').version")"
rm -f "dist/Cora-AI-Meeting-Notes-$V-"*.[dD][mM][gG]*  # nothing left over from an earlier build of this version
./scripts/build-app.sh --arch x64 "$@"
./scripts/build-app.sh --arch arm64 "$@"   # last: leaves this Mac's own helpers in capture/
FILES=("dist/Cora-AI-Meeting-Notes-$V-arm64.dmg" "dist/Cora-AI-Meeting-Notes-$V-x86_64.DMG")
for f in "${FILES[@]}"; do (cd dist && shasum -a 256 -c "$(basename "$f").sha256"); done
echo "Publish all four files:"
printf '  gh release create v%s' "$V"; for f in "${FILES[@]}"; do printf ' \\\n    %s %s.sha256' "$f" "$f"; done; echo
