<div align="center">

# Cora

**The open-source, extensible AI note-taker for your Mac. It listens to your meetings, helps you in real time, and organises your work behind the scenes.**

[Install](#install) · [What it does](#what-it-does) · [Plugins](#plugins) · [Use it from any AI (MCP)](#use-your-meetings-from-any-ai-mcp) · [Contributing](#contributing)

[![Latest release](https://img.shields.io/github/v/release/mkdsrt10/cora-ai-meeting-notes?label=release)](https://github.com/mkdsrt10/cora-ai-meeting-notes/releases/latest)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![macOS 14+ · Apple Silicon and Intel](https://img.shields.io/badge/macOS-14%2B%20%C2%B7%20Apple%20Silicon%20%2B%20Intel-black)
[![Stars](https://img.shields.io/github/stars/mkdsrt10/cora-ai-meeting-notes?style=flat&logo=github)](https://github.com/mkdsrt10/cora-ai-meeting-notes/stargazers)
[![Forks](https://img.shields.io/github/forks/mkdsrt10/cora-ai-meeting-notes?style=flat)](https://github.com/mkdsrt10/cora-ai-meeting-notes/forks)
[![Issues](https://img.shields.io/github/issues/mkdsrt10/cora-ai-meeting-notes)](https://github.com/mkdsrt10/cora-ai-meeting-notes/issues)
[![Last commit](https://img.shields.io/github/last-commit/mkdsrt10/cora-ai-meeting-notes/main)](https://github.com/mkdsrt10/cora-ai-meeting-notes/commits/main)
[![Models on Hugging Face](https://img.shields.io/badge/%F0%9F%A4%97%20models-Hugging%20Face-yellow)](https://huggingface.co/mayank-dubey-ai)

**If Cora is useful or interesting, a ⭐ helps others find it.** Feature ideas and bug reports go in [Issues](https://github.com/mkdsrt10/cora-ai-meeting-notes/issues).

<img src="docs/images/cora-hero.png" alt="Cora: every call written up, yours to own" width="860">

</div>

Cora is a **personalised harness for your working life**. It notices your calls, records them with
no bot in the meeting, writes up who said what and what was decided, remembers the people and
projects behind every conversation, and then hands the follow-ups to the tools you already use,
only after you confirm.

It is the open, local-first, customizable answer to closed AI note-takers like
[Granola](https://www.granola.ai): you can read how it works, run it on a model you choose, add
capabilities with plugins, and let other AI tools query your meetings.

## Why Cora

| | Typical AI note-taker | Cora |
|---|---|---|
| Source | Closed | **MIT, all of it** |
| Where it runs | Vendor's cloud | **Your Mac by default** (a compact speech model + a local LLM); cloud is an opt-in you pick |
| Model | Whatever they choose | **Bring your own**: local, your fine-tuned Whisper, or your own cloud key |
| Meeting bot | Often joins the call | **None**: captures system audio + mic natively |
| Extend it | Their roadmap | **Plugins**, MCP server, plain SQLite + Markdown on disk |
| Acts on notes | Copy-paste | **Confirmed write-back** to Notion and Slack, nothing sent until you click |
| Hinglish | Varies by product | **Tuned model, public weights**, live captions included |

## What it does

<p align="center"><img src="docs/images/call-prompt.png" alt="Cora asks when it detects a Google Meet call" width="420"></p>

<table>
<tr>
<td width="50%"><img src="docs/images/new-look-meeting.png" alt="A meeting page with overview, action items and decisions"><br><sub><b>Each meeting is one page:</b> overview, action items with owners, decisions, open questions.</sub></td>
<td width="50%"><img src="docs/images/new-look-transcript.png" alt="Transcript with a named speaker on every line"><br><sub><b>Named speakers on every line</b>, in the language people actually spoke.</sub></td>
</tr>
<tr>
<td width="50%"><img src="docs/images/new-look-home.png" alt="Home: all meetings, filters and folders"><br><sub><b>Home:</b> every meeting, searchable, with folders and filters.</sub></td>
<td width="50%"><img src="docs/images/new-look-command-menu.png" alt="Command menu opened with Cmd+K"><br><sub><b>⌘K</b> to search meetings or run anything.</sub></td>
</tr>
</table>
<p align="center"><sub>Screenshots use a fictional demo workspace, not real meetings.</sub></p>

- **Picks up the meeting.** Detects Zoom, Google Meet, Teams and Slack huddles, asks the moment you
  join, and stops when you leave. No meeting bot, no extra guest.
- **Real-time support.** Live captions during the call, plus a draft transcript and draft notes while
  you are still talking. On-device captions run on this Mac, including Hinglish on 16 GB+ Apple Silicon.
- **Knows who said what.** Reads the call's participant list through macOS Accessibility, matches it to
  the transcript timing, and builds a local people directory over time.
- **Fluent in Hinglish.** Hindi and English in one sentence, written the way it was spoken.
- **Sees what's on screen.** Snap a slide or dashboard (⌘⇧S); Apple Vision OCR reads it on your Mac
  and the numbers land in your notes next to what was said.
- **Notes you can act on.** With no key and no notes model, quick notes pick the action items,
  decisions, questions and topics straight from the transcript. For written notes, connect an AI
  provider or download a local notes model in Settings.
- **Remembers your world.** Each call is primed with its participants, title, your own notes, slide
  text, past meetings with the same people and your vocabulary, so names and jargon come out right.
- **Organises your work behind the scenes.** Action items are real records that survive reprocessing.
  Cora proposes Notion Tasks and Slack messages for them; you review and confirm each one.
- **A workspace, not a file dump.** Sidebar, Home, ⌘K to search and run anything, each meeting as one
  page with Notes, Transcript and Action items, People and Memory. Light and dark themes.
- **Export** any meeting to Markdown, with or without the transcript.

## Built for India's multilingual developers

Most AI note-takers are built English-first. Indian engineering teams don't talk that way: a standup
is Hindi and English in the same sentence ("…aur agar hum rush karenge toh support tickets double ho
jayenge"). That is where generic transcription and note extraction fall apart, so Cora treats it as a
first-class case rather than an add-on.

- **A Hinglish-tuned transcription model.** Fine-tuned Whisper large-v3-turbo, public on Hugging Face:
  [`whisper-large-v3-turbo-hinglish`](https://huggingface.co/mayank-dubey-ai/whisper-large-v3-turbo-hinglish)
  and its [MLX build](https://huggingface.co/mayank-dubey-ai/whisper-large-v3-turbo-hinglish-mlx) for
  Apple Silicon (also [`tara-mlx`](https://huggingface.co/mayank-dubey-ai/tara-mlx)). Use it on your own
  recordings or swap in your own checkpoint.
- **Written the way people read it.** Romanized Hinglish by default (Devanagari from the model is
  converted, original kept), with a `native` script option.
- **Commitments in Hindi are caught.** Hindi drops the subject ("bhej dungi", "kar dunga"), so an
  English "I will…" pattern recalled as few as 1 in 10 real commitments. Cora's extraction recognises
  those verb forms ([`python/pipeline/notes.py`](python/pipeline/notes.py), details in
  [docs/RESEARCH.md](docs/RESEARCH.md)).
- **Live Hinglish captions on your Mac.** On our own Hinglish calls the Turbo Hinglish model caught
  roughly 68–73% of the words in the full transcript while captioning live, against 17–24% for Apple's
  on-device engine (16 GB+ Apple Silicon; about a second behind).
- **Your calls stay on your machine by default**, which matters when the call is about a customer's
  code or a client's data. Cloud transcription is an opt-in you choose.

**How this compares with the industry, honestly.** We have not benchmarked individual commercial
products, so we make no claim to beat any of them. The numbers above are self-reported, from our own
recordings, and not an independent benchmark. What we can offer is the thing closed tools can't: the
model, the pipeline and the evaluation tools are all open, so you can measure Cora on *your* audio with
[`tools/asr_bench.py`](tools/asr_bench.py) ([how](docs/ASR_BENCHMARK.md)) and swap the model if another
one wins.

## Plugins

Cora's core (record → transcribe → identify speakers → write notes) is self-contained. Everything
else is a plugin that core never imports directly, so a plugin can be switched off or deleted without
touching the core.

| Plugin | What it does | Status |
|---|---|---|
| `todo` | Action items as records, with a To-dos view | Shipped |
| `notion` | Suggests a Task (or a link to an existing one) for each action item, assignee filled in; sync both ways | Shipped |
| `slack` | Sends selected action items to Slack as one message | Shipped |
| `coaching` | Meeting archetype, delivery metrics, practice loop | Early prototype, off by default, **calls Google Gemini** (see its README) |

**The rule for every plugin that writes outside your Mac:** it produces a *Proposal*. Nothing leaves
until you click Confirm. Connections (Notion, Slack tokens) are yours, stored in the macOS Keychain,
and every write acts as you. Setup: [docs/NOTION_SETUP.md](docs/NOTION_SETUP.md). Design:
[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) and [docs/specs/plugin-harness-local-proof.md](docs/specs/plugin-harness-local-proof.md).
A documented plugin SDK is next; until then the shipped plugins in [`plugins/`](plugins) are the reference.

## Use your meetings from any AI (MCP)

Cora ships a read-only [MCP](https://modelcontextprotocol.io) server (`python/mcp_server.py`, stdio) so
Claude, Cursor or any MCP client can ask your meeting memory things like *"what did we agree in
standup?"*. Tools include `cora_search_meetings`, `cora_get_transcript`, `cora_get_summary`,
`cora_get_enhanced_notes`, `cora_list_people`, `cora_get_person`, `cora_get_live_transcript` and
`cora_get_live_status`. It reads your local database; nothing is uploaded by Cora.

## Research: making small local models work on real meetings

Most of the work in Cora was not the model, it was the pipeline around it. Small on-device models
(4B and under) failed on real, multi-speaker, code-mixed calls for reasons ordinary benchmarks miss.
[docs/RESEARCH.md](docs/RESEARCH.md) documents each failure, how it was diagnosed and the fix:

- **Multi-track audio silently collapsed to mono** before the model ever heard it.
- **Shallow Whisper decoders loop on silence**, and the standard temperature-fallback fix makes it
  worse: it produces non-repeating nonsense that slips past Whisper's own repetition check.
- **Action-item extraction misses commitments in pro-drop languages.** Hindi encodes the subject in the
  verb ("bhej dungi"), so an English "I will…" pattern recalled as few as 1 in 10 real commitments.
  A deterministic pre-filter fixed this ([`python/pipeline/notes.py`](python/pipeline/notes.py)).
- **A long-lived process leaks GPU memory** until the Mac starts swapping.

Hindi-English (Hinglish) is where these failures show up hardest, so that is where we tuned; see
[Built for India's multilingual developers](#built-for-indias-multilingual-developers) for the models and numbers.

## Why this exists

Camera phones didn't make everyone a photographer; they made a good photo the default. Having someone
smart take notes in every meeting should work the same way, but today it mostly means renting that
intelligence from a cloud vendor, one recording at a time.

Cora is a bet on the other direction: people should **own** that intelligence — their meetings, their
transcripts and the model reading them, on hardware they already have. Local models keep improving,
and building in the open is how we push until local isn't a compromise. The door stays open to a cloud
model for anyone who wants the extra accuracy. If you build something on Cora, I'd love to hear about
it. See [Contributing](#contributing).

> **Honest about trade-offs.** On our own week of real calls, local notes are weaker than Gemini's
> (fewer real action items, no owners) before the plugin harness adds context. The numbers and the
> method are in [docs/RESEARCH.md](docs/RESEARCH.md). We would rather show you than hide it.

## Requirements

- macOS 14+ on Apple Silicon (M1 or later) or Intel (with AVX2: any Mac that runs macOS 14). On Intel,
  local notes are very slow (connect any AI provider instead), and local Hinglish live captions and Local · Thorough are missing: [docs/INTEL.md](docs/INTEL.md).
- 16 GB+ recommended for fully local processing; on smaller Macs Cora suggests cloud processing once you connect an AI provider, and
  never sends anything to the cloud without your explicit choice.

## Install

```bash
curl -fsSL https://raw.githubusercontent.com/mkdsrt10/cora-ai-meeting-notes/production/scripts/install.sh | bash
```

Downloads the latest release, verifies its SHA-256, and installs the app. No account, no API key needed
to start. Cora is open source and **not notarized** (that needs a paid Apple Developer ID), so a
browser-downloaded DMG shows a "can't verify" warning; the script avoids it. Read the short script
first if you like. Details and the manual DMG route: [docs/INSTALL.md](docs/INSTALL.md).

The installer picks the build for your Mac's chip. The one model Cora downloads by itself is for speech
(Nemotron 3.5, 0.5 GB, from Hugging Face). On first launch macOS
asks for **Microphone**, **Screen Recording** (to capture the other side of the call; no video is
recorded) and **Accessibility** (to read who is speaking).

Or build from source:

## Quickstart (from source)

```bash
git clone https://github.com/mkdsrt10/cora-ai-meeting-notes.git
cd cora-ai-meeting-notes
make setup   # checks the Mac, installs locked Python + Node deps, builds native helpers
make dev     # launches the app
```

The repo can live anywhere — nothing assumes a particular path. On first launch macOS asks for
**Microphone**, **Screen Recording** (required by ScreenCaptureKit to capture the other side of the
call — no video is recorded) and **Accessibility** (to read who is speaking in your meeting app).
See [docs/SETUP.md](docs/SETUP.md) for permissions, troubleshooting and running a second dev
instance.

Models are not bundled; the first run downloads public ones from Hugging Face
(see [docs/transcription.md](docs/transcription.md#on-this-mac)). You can pick
others in onboarding or point `local_whisper_models` at your own fine-tuned checkpoints.

| Command | What it does |
|---|---|
| `make setup` | One-time machine setup (idempotent) |
| `make dev` | Build native helpers if needed, start the app |
| `make app` | Build a self-contained `.app` and `.dmg` in `dist/` |
| `make build-native` | Compile the Swift helpers in `capture/` and `bin/` |
| `make lint` / `make test` | ruff + ESLint (+ cross-file UI lint) / pytest — the same checks CI runs |

## Where your data lives

Code and data are separate. All recordings, transcripts, notes, voice clips, logs, the SQLite DB
and your `config.json` live in the **data directory**, which is created owner-only (`0700`, files
`0600`):

1. `$VOICECOACH_DATA_DIR` if set, otherwise
2. `~/voicecoach-desktop` if it already contains a database (installs predating this layout), otherwise
3. `~/Library/Application Support/Cora AI Meeting Notes`.

## Configuration

`config.json` in the data directory (created from [`config.example.json`](config.example.json) on
first run):

| Key | Purpose |
|---|---|
| `whisper_model` | Speech model used when no local fine-tuned model is configured: a compact model from [docs/transcription.md](docs/transcription.md#on-this-mac), or on Apple Silicon any MLX Whisper repo |
| `local_whisper_models` | Your own checkpoints, in priority order: `[{"path": "~/my-whisper-mlx", "label": "..."}]` |
| `transcription_vocabulary_hint` | A static base hint biasing Whisper's spelling, combined at runtime with a glossary from known people and past transcripts |
| `silence_min_gap_seconds` / `silence_threshold_db` | Tuning for the dead-air detection that runs before local transcription |
| `plugins.<name>.enabled` | Turn an installed plugin on/off without deleting it — see [Plugins](#plugins) |
| `enterprise_lockdown` | `true` disables every outbound feature — see [Security](#security) |
| `transcript_script` | `roman` (default): Romanized Hinglish — Devanagari from the ASR is converted (original kept as training data); `native`: leave as transcribed |
| `local_tracing` | Local AI-call trace store for retraining and benchmarks — see [docs/TRACING.md](docs/TRACING.md) |
| `participant_stopwords` | Extra words (e.g. your workspace/org name) that should never be treated as a participant name |

Cloud credentials (only needed for optional cloud features) are stored in the macOS Keychain, with a
fallback file at `~/.config/cora/credentials.json` (0600) — never in this repo and never in the
SQLite database.

## Architecture

```
src/main.js            tray, windows, IPC, capture/recording state machine
src-tauri/             the app's Rust shell: runs src/main.js, windows and macOS calls
src/main/              paths.js (code vs data), api-client.js (token, server handshake), security.js
src/ui/web/js/         dashboard UI — ordered classic scripts, one feature per file (see index.html)
capture/, bin/         Swift helpers: dual-track capture, mic activity, active speaker, OCR
python/server.py       starts the local API
python/api/            router, auth (token/Host/Origin), http handler, views, routes/<area>.py
python/pipeline/       config · audio · vocabulary · transcribe · speakers · llm · notes · runner
python/                db, credentials, paths, policy (lockdown), ai_trace, transcript_edit, …
plugins/               optional, independently loadable plugins (see Plugins below)
tools/                 traces, audio repair, model conversion, dataset tools
tests/                 pytest suite (API security, pipeline pieces, tracing, editing)
```

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the full picture. Data flows: capture → `inbox/` → archive (two-track audio + playback mix) →
`pipeline.runner` (silence detection → chunked Whisper → speaker attribution → LLM speaker naming →
enhanced notes) → SQLite + files in the recording folder → UI / MCP. Every AI call is recorded in the
local trace store.

`python/paths.py` is the single source of truth for code vs. data locations, and
`python/policy.py` holds the enterprise-lockdown switch every outbound feature checks.

## Privacy

- Transcription, diarization, and note structuring run locally by default (`local_meeting_pipeline.py`).
- Voice reference clips used for local speaker recognition live in the data directory's `people/`
  folder — they never leave your machine.
- Langfuse tracing is **off** unless you supply your own project keys and enable it.
- An installed plugin can add its own network calls (see [Plugins](#plugins)) — none
  are enabled by default.

## Security

- The local API (`127.0.0.1:8765`) requires a per-launch token: the app window gets it as an
  HttpOnly `SameSite=Strict` cookie, local tools send `X-VC-Token` (read from `.api_token` in the
  data directory, `0600`). Requests with a foreign `Host` or `Origin` are rejected, and POST bodies
  must be JSON — so websites in your browser can't read recordings or start a capture.
- Renderers are sandboxed, run under a strict Content-Security-Policy with no remote code or fonts,
  can't navigate away or open windows, and only our own pages may use the privileged IPC bridge.
- **Enterprise lockdown** (`"enterprise_lockdown": true` in `config.json`, or
  `VOICECOACH_ENTERPRISE_LOCKDOWN=1` via MDM, which the app can't override) blocks tracing, cloud LLM
  and transcription providers, VM sync and data contribution; only localhost model endpoints remain.


## Known limitations

- macOS only (Apple Silicon and Intel). Windows and Linux are not supported yet.
- On-device live captions are English-first; Hinglish live captions need a 16 GB+ Mac and the Whisper
  Turbo Hinglish model.
- Local notes quality trails a cloud model on action items and decisions; see [docs/RESEARCH.md](docs/RESEARCH.md).
- The plugin SDK is not yet documented; the coaching plugin is an unfinished prototype.

## Contributing

Contributions are welcome — see [CONTRIBUTING.md](CONTRIBUTING.md) for setup, the code map and PR
checklist, and [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md). Please report vulnerabilities privately as
described in [SECURITY.md](SECURITY.md).

## License

[MIT](LICENSE) © 2026 [Mayank Dubey](https://github.com/mkdsrt10). You're free to use, modify,
fork and build commercial products on this code — the one condition MIT asks for in return is
keeping that copyright notice in copies or forks, so the origin stays attributed. Please don't
strip it or re-attribute the project to someone else.
