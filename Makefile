# Cora developer entry points. Run `make setup` once on a fresh Mac.
SWIFTC ?= swiftc
# Deployment target must match LSMinimumSystemVersion in package.json: without it swiftc links
# against the build Mac's OS and the helper aborts at load on any older macOS (dyld "Symbol not found").
MACOS_MIN ?= 14.0
# The Mac's chip, not the shell's: a Terminal under Rosetta says x86_64.
SWIFT_ARCH ?= $(shell [ "$$(sysctl -n hw.optional.arm64 2>/dev/null)" = 1 ] && echo arm64 || uname -m)
ARCH_STAMP := build/.helpers-$(SWIFT_ARCH)
SWIFT_FLAGS ?= -O -target $(SWIFT_ARCH)-apple-macos$(MACOS_MIN)
NATIVE := capture/dual-capture capture/live-engine capture/mic-watch capture/speaker-watch bin/mac-ocr

.PHONY: setup build-native dev lint test clean install-app app release

setup:
	./scripts/bootstrap.sh

build-native: $(NATIVE)

capture/dual-capture: capture/DualCapture.swift
capture/live-engine: capture/LiveEngine.swift
capture/mic-watch: capture/MicWatcher.swift
capture/speaker-watch: capture/SpeakerWatcher.swift
# The live-call snippet shared with src/meeting-detector.js is generated into
# SpeakerWatcher.swift (see scripts/gen-live-call-snippet.js); regenerate it first.
capture/SpeakerWatcher.swift: capture/live-call-snippet.js scripts/gen-live-call-snippet.js
	node scripts/gen-live-call-snippet.js
bin/mac-ocr: bin/mac_ocr.swift

# Rebuild the helpers when they were last built for the other chip.
$(ARCH_STAMP):
	@mkdir -p build && rm -f build/.helpers-* && touch $@

$(NATIVE): $(ARCH_STAMP)
	$(SWIFTC) $(SWIFT_FLAGS) -o $@ $(filter %.swift,$^)
	codesign --force --sign - $@

dev: build-native
	npm start

app:  ## build the self-contained .app and .dmg for this Mac in dist/
	./scripts/build-app.sh

release:  ## build the Apple Silicon and Intel downloads together (on an Apple Silicon Mac, to check both)
	./scripts/build-release.sh

install-app:  ## refresh the code inside /Applications/Cora.app (quit it first)
	./scripts/install-app.sh

lint:
	uv run ruff check python plugins tools tests
	npx --no-install eslint src test/js
	node scripts/lint-ui.js

test:
	uv run pytest -m "not mlx"
	npm run --silent test:js

clean:
	rm -f $(NATIVE)
