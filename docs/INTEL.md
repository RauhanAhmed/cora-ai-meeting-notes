# Intel and Apple Silicon

Cora ships one build per chip from the same code. Everything works on both; what differs is which engine
runs the models, because MLX only supports Apple Silicon.

| | Apple Silicon | Intel |
|---|---|---|
| Speech to text | compact models through transcribe.cpp (Metal), or any MLX Whisper checkpoint | the same compact models through transcribe.cpp (CPU, AVX2) |
| Notes | quick notes by default; an AI provider, or MLX (Qwen3 4B and others) if you download it | the same, with llama.cpp; a local notes model is far slower than the call itself |
| Multilingual live captions on this Mac, with Hindi | yes, 16 GB+ | yes, 16 GB+ (about two thirds of a core) |
| Hinglish live captions on this Mac | yes, 16 GB+ | no (MLX only) |
| Local · Thorough | yes | no; Local · Light or Cloud |
| Mode chosen for you | this Mac until you connect an AI provider; then by memory | this Mac until you connect an AI provider; then Cloud |

`python/pipeline/local_engine.py` is the only place that decides which engine a model needs. A saved model
that cannot run on this chip (a restored backup, Migration Assistant) falls back to the default.

## Building

The app is a small Rust shell ([Tauri](https://tauri.app), `src-tauri/`) around the JavaScript in `src/` and the
Python in `python/`. `make app` builds it for the Mac it runs on, `scripts/build-app.sh --arch arm64|x64` for a
given chip, and `make release` for both:

| Built on | Apple Silicon app | Intel app |
|---|---|---|
| Apple Silicon Mac with Rosetta | built and started | built and started, through Rosetta |
| Intel Mac | put together, **never started**: try it on an M-series Mac first | built and started |

`make dev` runs the same code in Electron, which starts faster while working on it; `scripts/build-app.sh
--electron` packages that shell. On Intel, `scripts/build-app.sh`
compiles a few parts that have no usable Intel download: `cryptography` (with a static OpenSSL), and
`llama.cpp` and `transcribe.cpp`, whose published Intel builds leave out AVX2 and run about four times
slower. The compiler targets AVX2, FMA and F16C, never the build machine's own newer instructions, so the
result runs on every Intel Mac that supports macOS 14.

## Releases and updates

A release holds both images and their checksums:

- `Cora-AI-Meeting-Notes-<version>-arm64.dmg`
- `Cora-AI-Meeting-Notes-<version>-x86_64.DMG`

The capital `.DMG` is deliberate. Cora 1.0.1 and older take the first asset ending in `.dmg`, whatever its
chip, so the Intel image must not match. Newer versions choose by chip name.

macOS ties the Microphone, Screen Recording and Accessibility grants to the signing certificate: sign both
builds with the same one (`scripts/signing-setup.sh`), or people are asked again after an update.
