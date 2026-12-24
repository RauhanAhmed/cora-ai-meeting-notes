"""Transcriber: the one way Cora turns speech into timed text.

    segments, duration, speech_s = transcriber(profile).transcribe(audio_path, context=..., prompt=...)

The Processing profile's `transcription` picks the engine (ENGINES). Behind
the interface this module owns: lockdown, dead-air removal, mapping times
back onto the recording, cleanup of repeated/inverted segments, tracing,
and for hosted engines the windowed ladder (pipeline/windowed.py: retry,
split, validate, snap to speech boundaries). A Window the hosted engine keeps
rejecting or refuses is transcribed by local Whisper when its model is
downloaded, else kept as a gap; every segment carries `engine` ("gemini",
"openai_compatible", "local" or "gap"), so the substitution is never quiet.

Engines:
  local              on-device model in pause-bounded chunks (local_engine.py)
  gemini             Gemini audio, multi-minute windows (pipeline/gemini_asr.py)
  openai_compatible  POST {base_url}/audio/transcriptions on the profile's
                     OpenAI-compatible endpoint (OpenAI, Groq, a local server)
"""
from __future__ import annotations

import os
import shutil
import time
from pathlib import Path
from typing import Any, Callable, Optional, Sequence

import ai_trace
import policy

ENGINES = ("local", "gemini", "openai_compatible")
# Speech-to-text model per OpenAI-compatible preset; override with the
# `openai_asr_model` setting.
OPENAI_AUDIO_DEFAULTS = {"groq": "whisper-large-v3"}
OPENAI_AUDIO_DEFAULT = "whisper-1"

Segments = list[dict[str, Any]]


class Transcriber:
    """See the module docstring. `engine` and `model` say what transcribes."""

    def __init__(self, adapter: Any, *, engine: str, model: str) -> None:
        self._adapter, self.engine, self.model = adapter, engine, model

    @property
    def validation(self) -> Optional[dict[str, int]]:
        """Hosted engines: how often each asr_validate rule fired this run
        (and turns clamped); None for an engine that validates nothing."""
        stats = getattr(self._adapter, "stats", None)
        return None if stats is None else dict(stats)

    def transcribe(self, audio_path: Path, *, prompt: str = "", context: Any = None,
                   prompt_for: Optional[Callable[[float, float], str]] = None, offset: float = 0.0,
                   keep_audio_in: Optional[Path] = None, cuts: Sequence[float] = ()) -> tuple[Segments, float, float]:
        """Transcribe one audio file. Returns (segments on the file's own
        timeline, audio duration, seconds of speech).

        prompt / prompt_for(start, end): Whisper initial prompts (local).
        context: a MeetingContext, for hosted engines' per-window glossary.
        offset: this file's start within the whole recording (context lookups).
        keep_audio_in: folder that gets audio_transcribed.* (the silence-
        stripped audio the model heard), when audio is retained.
        cuts: where the speaker changes (speakers.voice_changes); on-device
        models never get two voices in one clip.

        Dead air is dropped before transcription: a long unbroken pass over
        true silence is exactly when Whisper's decoder hallucinates repeated
        phrases, and hosted engines bill for it.
        """
        import db
        from .audio import build_trimmed_audio, ensure_mixed_audio, find_speech_segments, probe_duration
        from .transcribe import clean_whisper_segments
        duration = probe_duration(audio_path)
        mixed = ensure_mixed_audio(audio_path)
        speech = find_speech_segments(mixed)
        speech_s = sum(end - start for start, end in speech)
        print(f"[ASR] {self.engine}:{self.model}: {len(speech)} speech stretch(es), {speech_s:.0f}s of {duration:.0f}s kept "
              f"({100 * speech_s / duration:.0f}% — {duration - speech_s:.0f}s of silence skipped)", flush=True)
        trimmed, mapping = build_trimmed_audio(mixed, speech)
        t0 = time.time()
        try:
            segments = self._adapter.segments(mixed, speech, dict(prompt=prompt, prompt_for=prompt_for, context=context,
                                                                 offset=offset, trimmed=trimmed, mapping=mapping, cuts=cuts))
        finally:
            if mixed != audio_path:
                mixed.unlink(missing_ok=True)
            # Kept alongside audio.mov, so it follows the retain_audio opt-out;
            # saved even when transcription failed, since that's when it helps most.
            if keep_audio_in and db.get_setting("retain_audio", True):
                try:
                    shutil.copy2(trimmed, keep_audio_in / f"audio_transcribed{trimmed.suffix}")
                except Exception as exc:
                    print(f"[ASR] Failed to save post-processed transcription audio: {exc}", flush=True)
            trimmed.unlink(missing_ok=True)
        print(f"[ASR] STT completed in {time.time() - t0:.1f}s over {speech_s:.0f}s of speech", flush=True)
        segments.sort(key=lambda s: s["start"])
        # Gap markers have no text by design; cleanup would drop them.
        gaps = [s for s in segments if s.get("engine") == "gap"]
        kept = clean_whisper_segments([s for s in segments if s.get("engine") != "gap"]) + gaps
        kept.sort(key=lambda s: s["start"])
        return kept, duration, speech_s


def transcriber(profile: dict[str, Any]) -> Transcriber:
    """The Transcriber for a Processing profile (`transcription`, and
    `speech_provider`, else `provider`, for the OpenAI-compatible endpoint). Raises
    policy.LockdownError for a hosted engine under lockdown."""
    return _make(profile)


def _make(profile: dict[str, Any]) -> Transcriber:
    engine = profile.get("transcription") or "local"
    if engine not in ENGINES:
        raise ValueError(f"Unknown transcription engine: {engine}")
    if engine == "local":
        from .config import resolve_whisper_model
        model_id = resolve_whisper_model()
        return Transcriber(MlxWhisper(), engine=engine, model=Path(model_id).name if os.path.isabs(model_id) else model_id)
    if engine == "gemini":
        policy.require_outbound_allowed("Gemini transcription")
        from .gemini_asr import model_name, transcribe_window
        model = model_name()
        return Transcriber(Windowed(lambda clip, duration, block: transcribe_window(clip, duration, block, model=model),
                                    engine=engine), engine=engine, model=model)
    import credentials
    import db
    from .text_model import OPENAI_COMPATIBLE, resolve_base_url
    preset = profile.get("speech_provider") or profile.get("provider")
    preset = preset if preset in OPENAI_COMPATIBLE else "openai"
    settings = credentials.provider_settings(preset)
    base_url = resolve_base_url(preset, settings.get("base_url"))
    if not policy.provider_allowed(preset, base_url):
        raise policy.LockdownError("Hosted transcription is disabled by enterprise lockdown.")
    default = OPENAI_AUDIO_DEFAULTS.get(preset, OPENAI_AUDIO_DEFAULT)
    model = db.get_setting("openai_asr_model") or default
    saved_for = db.get_setting("openai_asr_model_for")
    if (saved_for and saved_for != preset) or model in {OPENAI_AUDIO_DEFAULT, *OPENAI_AUDIO_DEFAULTS.values()}:
        model = default  # the saved name belongs to another provider
    return Transcriber(Windowed(OpenAICompatibleAudio(base_url, settings.get("api_key") or "", model).window,
                                engine=engine), engine=engine, model=model)


# ---- adapters ---------------------------------------------------------------------
# segments(mixed_audio, speech_stretches, hints) -> segments on the original timeline.

class MlxWhisper:
    def segments(self, audio: Path, speech: list[tuple[float, float]], hints: dict[str, Any]) -> Segments:
        """Pause-bounded chunks: models without timestamp tokens (most
        fine-tunes) emit one segment per 30s window, which lumps several
        speakers into one turn; chunking between natural pauses gives
        turn-sized segments. Falls back to one pass over the spliced audio."""
        from .audio import _to_original_time
        from .transcribe import _transcribe_chunks, transcribe_local_mlx
        try:
            return _transcribe_chunks(audio, speech, hints["prompt"], hints["prompt_for"], hints.get("cuts", ()))
        except Exception as exc:
            print(f"[Local MLX] Chunked transcription failed, using single pass: {exc}", flush=True)
        result = transcribe_local_mlx(hints["trimmed"], prompt=hints["prompt"])
        mapping = hints["mapping"]
        return [{**seg, "start": _to_original_time(float(seg.get("start", 0.0)), mapping),
                 "end": _to_original_time(float(seg.get("end", 0.0)), mapping)} for seg in result.get("segments", [])]


def local_fallback(speech: list[tuple[float, float]], hints: dict[str, Any]
                   ) -> Optional[Callable[[Path, float, float], Segments]]:
    """fallback(audio, start, end) for windowed.transcribe_windows: local MLX
    Whisper over this recording's speech stretches inside [start, end],
    segments in absolute times. None when no local model is downloaded (team
    builds on Gemini ship none) or the engine isn't installed."""
    from . import config, local_engine
    model_id = config.resolve_whisper_model()
    if not (local_engine.installed(model_id) and config.model_ready(model_id)):
        return None

    def fallback(audio: Path, start: float, end: float) -> Segments:
        from . import transcribe
        inside = [(max(a, start), min(b, end)) for a, b in speech if b > start and a < end]
        return transcribe._transcribe_chunks(audio, inside, hints["prompt"], hints["prompt_for"], hints.get("cuts", ()))
    return fallback


def _memory_gb() -> float:
    import processing
    return float(processing.hardware().get("memory_gb") or 0)


class Windowed:
    """Hosted engines: multi-minute windows through windowed.transcribe_windows,
    with `window(clip, duration, context_block) -> raw turns` as the one call.
    `local(speech, hints)` builds the fallback for rejected Windows (None:
    none available). Under 16 GB of memory it is never built: loading local
    Whisper took a Cloud run from ~0.2 GB to 1.9 GB and froze an 8 GB Mac
    during a call (2026-11-13), so a rejected Window stays a marked gap and
    the Recording offers to process it in the cloud again. `stats` counts
    which validation rules fired (Transcriber.validation)."""

    def __init__(self, window: Callable[[Path, float, str], list[dict[str, Any]]], *, engine: str = "gemini",
                 local: Callable[..., Optional[Callable[[Path, float, float], Segments]]] = local_fallback,
                 memory_gb: Callable[[], float] = _memory_gb) -> None:
        from collections import Counter
        self.window, self.engine, self.local, self.memory_gb = window, engine, local, memory_gb
        self.stats: Counter = Counter()

    def segments(self, audio: Path, speech: list[tuple[float, float]], hints: dict[str, Any]) -> Segments:
        import processing
        from .context import MeetingContext
        from .windowed import LOW_MEMORY, NO_LOCAL_MODEL, transcribe_windows
        gb = self.memory_gb()
        low_memory = 0 < gb < processing.LOW_RAM_GB
        if low_memory:
            print(f"[Cloud ASR] {gb:g} GB of memory: a rejected Window stays a gap (no local fallback)", flush=True)
        return transcribe_windows(audio, speech, hints["context"] or MeetingContext(), offset=hints["offset"],
                                  caller=self.window, fallback=None if low_memory else self.local(speech, hints),
                                  provider=self.engine, no_fallback_reason=LOW_MEMORY if low_memory else NO_LOCAL_MODEL,
                                  stats=self.stats)


_RETRY_STATUS = frozenset({408, 409, 429, 500, 502, 503, 504})


def _whisper_prompt(block: str) -> str:
    """Names and terms from the hosted-engine context block, as a Whisper prompt
    (vocabulary only: Whisper prompts are spelling hints, not instructions)."""
    keep = ("Meeting title:", "Attendees:", "Names and terms")
    values = [line.split(":", 1)[1].strip() for line in block.splitlines()
              if line.startswith(keep) and ":" in line]
    return ", ".join(v for v in values if v)[:800]


class OpenAICompatibleAudio:
    """One window through POST {base_url}/audio/transcriptions (verbose_json)."""

    def __init__(self, base_url: str, api_key: str, model: str) -> None:
        self.base_url, self.api_key, self.model = base_url, api_key, model

    def window(self, clip: Path, duration: float, block: str) -> list[dict[str, Any]]:
        """Raw turns relative to the clip. Rate limits, server errors and
        dropped connections raise AsrCallError (retried by the ladder); a
        rejected key raises ProviderAuthError; other HTTP errors (unknown
        model) fail the run."""
        import requests

        from .errors import AUTH_STATUS, ProviderAuthError
        from .gemini_asr import AsrCallError
        from .text_model import refuse_redirect
        headers = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}
        mime = {".wav": "audio/wav", ".flac": "audio/flac"}.get(clip.suffix.lower(), "audio/flac")
        data = {"model": self.model, "response_format": "verbose_json", "prompt": _whisper_prompt(block)}
        fingerprint = ai_trace.file_fingerprint(clip)
        # Only sizes and counts are traced, never the transcript or the meeting's names.
        with ai_trace.span("transcription", "openai_compatible.window", provider="openai_compatible", model=self.model,
                           input={"audio": fingerprint}) as trace:
            try:
                res = requests.post(f"{self.base_url}/audio/transcriptions", headers=headers, data=data,
                                    files={"file": (clip.name, clip.read_bytes(), mime)}, timeout=300,
                                    allow_redirects=False)
                refuse_redirect(res, "openai_compatible")
                res.raise_for_status()
            except (requests.ConnectionError, requests.Timeout) as exc:
                raise AsrCallError(f"Transcription request failed: {exc}") from exc
            except requests.HTTPError as exc:
                status = getattr(exc.response, "status_code", None)
                if status in _RETRY_STATUS or status == 413:   # too large: the window is split
                    raise AsrCallError(f"Transcription request failed: {exc}") from exc
                if status in AUTH_STATUS:
                    raise ProviderAuthError("openai_compatible") from exc
                raise
            try:
                body = res.json()
            except ValueError as exc:
                raise AsrCallError("Transcription reply was not JSON") from exc
            if not isinstance(body, dict):
                raise AsrCallError("Transcription reply was not an object")
            raw = body.get("segments")
            if raw is None:
                text = str(body.get("text") or "").strip()
                raw = [{"start": 0.0, "end": duration, "text": text}] if text else []
            if not isinstance(raw, list):
                raise AsrCallError("Transcription reply had no segments list")
            turns = [{"start": s.get("start"), "end": s.get("end"), "text": str(s.get("text", "")).strip()}
                     for s in raw if isinstance(s, dict)]
            trace.set_output({"turns": len(turns)}, audio_s=fingerprint.get("duration_s"))
        return turns


class FakeTranscriber(Transcriber):
    """Test stand-in: returns `segments` without touching audio."""

    def __init__(self, segments: Segments, *, engine: str = "local", model: str = "fake") -> None:
        super().__init__(None, engine=engine, model=model)
        self._segments = segments

    def transcribe(self, audio_path: Path, **kwargs: Any) -> tuple[Segments, float, float]:
        segments = [dict(s) for s in self._segments]
        end = max((s["end"] for s in segments), default=0.0)
        return segments, end, end
