# Transcription engines

Cora transcribes on your Mac by default (see [On this Mac](#on-this-mac)). For Hindi-English meetings where you want
the best accuracy, you can switch one setting to use Google Gemini instead.

## On this Mac

These run on Apple Silicon and Intel through [transcribe.cpp](https://github.com/handy-computer/transcribe.cpp).
Pick one under **Settings > Processing & models**; the language is detected.

| Model | Download | English error | Hindi error | Mixed Hindi-English calls | Speed on Intel |
|---|---|---|---|---|---|
| **Nemotron 3.5 0.6B** (default) | 0.50 GB | 8.2% | 14.9% | 51% | 7x real time |
| Cohere Transcribe 2 Nano | 0.33 GB | 4.2% | no Hindi | 81% | 12x |
| Qwen3-ASR 0.6B | 0.59 GB | 4.2%* | 12.7%* | 56% | 2x |
| Whisper large-v3 turbo | 0.54 GB | 4.4%* | 18.9%* | 80% | about 1.5x |

English and Hindi: word error rate on 40 FLEURS clips each (6-core Intel Mac, 4-bit models); `*` is the
figure published for the model, not measured here. Mixed calls: words that differ from a cloud model's transcript
of the same 257 seconds of real meetings, ignoring spelling. That transcript has errors of its own, so use the
column to rank models, not as an error rate.

Cora cuts the audio where the speaker changes before it transcribes, so with any of these models a line
nearly always holds one voice. Mixed Hindi-English stays the hardest case for every small model:
on Apple Silicon, Whisper Turbo Hinglish (1.6 GB, MLX) is tuned for it, and Gemini below is the most accurate.

An update never switches or re-downloads a speech model you already use.

## Using Gemini

1. **Settings > Where models run > Gemini**: add an AI Studio API key, or use Google Cloud (Vertex AI).
   Use a **paid / billing-enabled** key or Vertex: on the AI Studio free tier Google may use your audio
   to improve its products.
2. **Settings > On-Device Models > Transcription engine**: choose *Google Gemini*.
3. Record as usual. Re-run an old meeting with **Retranscribe & Re-summarize**.

Each recording's privacy note says which engine transcribed it ("Speech audio was sent to Google Gemini
for transcription..." or "No audio or text left this device"). Notes are still written by the local model
unless you chose a cloud notes provider.

## What is sent

Only speech, as lossless FLAC, in windows of about four minutes (silence is skipped), plus the meeting
title, attendee names, your name, and a glossary of names/terms from this meeting's notes, screenshots and
vocabulary. That is about 15-17 requests per hour of meeting. Audio is about 32 tokens per second, so roughly
115k input tokens per hour; check Google's current pricing for the model you picked.

Nothing is sent when `enterprise_lockdown` is on: the engine is forced back to local, whatever Settings says.

## How it works

`pipeline/windows.py` cuts the speech into windows at the longest pauses. `pipeline/gemini_asr.py` asks the
model for structured turns (`start`, `end`, `text` relative to the window) with no speaker labels; speaker
attribution is unchanged (Accessibility timeline, then mic/system loudness). `pipeline/asr_validate.py` rejects
answers that drop speech, run away, echo the prompt or have broken timestamps, and snaps times to the local
speech detector. A rejected window is retried, then split at a balanced pause or at the midpoint for continuous speech. Up to two levels of smaller-clip retries are allowed (at most 21 requests per original window); if it still fails the
transcription **fails with an error** (the previous transcript is kept). It never silently falls back to
another engine.

The speech detector (`pipeline/audio.py` `find_speech_segments`, shared by local Whisper chunking and cloud
windows) works relative to each recording's own noise floor: the 10th percentile of RMS over 100 ms frames of
the audio it is given. Speech is anything at least 10 dB above that floor; the strict detector used for the
coverage check needs 18 dB. A measured floor above -45 dBFS is clamped to -45 before the margin is added:
such a recording has no quiet frames (speech end to end), so its "floor" is speech and would otherwise cut out
the quieter half of it. A floor below -80 dBFS (exact digital silence from a muted mic) is raised to -80, since
a threshold under one 16-bit step never detects silence. Neither threshold ever goes above -20 dBFS. Both overrides are optional and absent from config.example.json: setting
`silence_threshold_db` (main) or `strict_silence_threshold_db` (strict) in config.json, e.g. `"-45dB"`, pins a
fixed threshold instead. An empty string counts as unset, and so does `"-50dB"` for `silence_threshold_db`:
older builds copied that value from the example into every data dir, so it is ignored (with a log line) to let
existing installs use the relative detector. Pin a different value, e.g. `"-51dB"`, to keep a fixed threshold.

The model defaults to your configured Gemini model; set the `cloud_asr_model` setting to pin one.

## Not for regulated data yet

This is the dogfooding version. Before a HIPAA or DoD customer enables it, the hardening in
[planning/transcription-gemini.md](planning/transcription-gemini.md) (`TX:T-G1`) has to land: a Vertex-only
client with a pinned region, audited consent, and a lockdown guard on every call site. Until then keep those
meetings on *On this Mac*.

## Compare engines on your own meetings

`python tools/asr_bench.py` scores engines against a corrected transcript; see
[ASR_BENCHMARK.md](ASR_BENCHMARK.md).
