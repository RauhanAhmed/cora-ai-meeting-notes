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
| Recommended mode | by memory | Cloud, with whichever provider you connect |

`python/pipeline/local_engine.py` is the only place that decides which engine a model needs. A saved model
that cannot run on this chip (a restored backup, Migration Assistant) falls back to the default.

## Building

`make setup`, `make dev` and `make app` build for the Mac they run on. On Intel, `scripts/build-app.sh`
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
