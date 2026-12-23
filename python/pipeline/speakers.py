"""Who said what: Accessibility timeline, mic/system tracks, roster, LLM naming."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Optional

import db
from participants import _BAD_PARTICIPANT_WORDS, clean_and_validate_participant, same_person_name  # noqa: F401
from .audio import audio_stream_count, track_levels, track_mean_volume
from .common import _parse_ts, _write_progress


def _load_continuation_segments(folder: Path) -> tuple[list[dict[str, Any]], float]:
    """If this recording is linked as a continuation of an earlier one
    (metadata.continues_recording_id, set when it was started via the
    notepad's "Add to this recording" button), load that parent's already-
    diarized segments and the time offset to shift
    this recording's own segments by — so the transcript reads as one
    continuous timeline (parent ends at 10:00, this recording's 00:00 becomes
    10:00) even though the two recordings stay entirely separate audio files
    on disk. Returns ([], 0.0) if there's no parent or it can't be read —
    this recording's own segments are used unshifted, same as before."""
    parent_id = (db.get_recording_data(folder.name, "metadata") or {}).get("continues_recording_id")
    if not parent_id:
        return [], 0.0
    parent_diarization_path = folder.parent / parent_id / "diarization.json"
    if not parent_diarization_path.exists():
        parent_diarization_path = folder.parent / parent_id / "gemini_diarization.json"
    if not parent_diarization_path.exists():
        print(f"[Local Pipeline] continues_recording_id={parent_id} but that recording has no diarization yet — skipping merge.", flush=True)
        return [], 0.0
    try:
        parent_segments = json.loads(parent_diarization_path.read_text()).get("segments", [])
    except Exception as exc:
        print(f"[Local Pipeline] Failed to load parent segments for continuation: {exc}", flush=True)
        return [], 0.0
    offset = max((_parse_ts(s.get("end", "00:00")) for s in parent_segments), default=0.0)
    return parent_segments, offset


STUCK_MARK_SECONDS = 180.0


def timeline_name(part: int = 1) -> str:
    """The tile timeline of audio.mov, or of audio_part<N>.mov ("Add to this meeting")."""
    return "speakers_timeline.json" if part == 1 else f"speakers_timeline_part{part}.json"


def load_accessibility_timeline(folder: Path, part: int = 1) -> list[dict[str, Any]]:
    """Load real speaker turns captured via AXUIElement watcher during meeting."""
    try:
        data = json.loads((folder / timeline_name(part)).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [t for t in data if isinstance(t, dict)] if isinstance(data, list) else []


TILE_SHIFTS = (-1.0, 2.5)  # how far the tiles may run ahead of / behind the audio
_STEP = 0.1


class _Voices:
    """When the call track and the mic alone are loud, against when tiles are
    lit, on one 0.1 s grid. Key True is the user, False everyone else."""

    def __init__(self, mic: list[float], call: list[float]) -> None:
        import numpy as np
        self.n = min(len(mic), len(call))
        mic_db, call_db = np.array(mic[:self.n]), np.array(call[:self.n])
        self.loud = {False: call_db > -45, True: (mic_db > -40) & (call_db < -50)}

    def lit(self, turns: list[dict[str, Any]], pad: float = 0.0):
        import numpy as np
        out = {False: np.zeros(self.n, bool), True: np.zeros(self.n, bool)}
        for turn in turns:
            start, end = turn.get("start_sec", 0.0) - pad, turn.get("end_sec", 0.0) + pad
            out[_is_me(turn)][max(0, round(start / _STEP)):max(0, round(end / _STEP))] = True
        return out


def _is_me(turn: dict[str, Any]) -> bool:
    return bool(turn.get("is_self") or same_person_name(turn.get("speaker_name"), _self_name()))


def tile_delay(timeline: list[dict[str, Any]], mic: list[float], call: list[float]) -> float:
    """Seconds the tiles light up after the voice they mark (negative: before),
    measured from this Recording: the shift at which "someone else is lit" best
    matches the call track being loud, and "you are lit" the mic alone being
    loud. Call apps differ (Slack ran about 1.3 s late), so it is measured, not
    assumed. 0.0 with too little speech, or when no shift clearly fits better."""
    import numpy as np

    voices = _Voices(mic, call)
    n = voices.n
    if not timeline or n * _STEP < 20:
        return 0.0
    lit = voices.lit(timeline)
    usable = [k for k in (False, True) if min(voices.loud[k].sum(), lit[k].sum()) * _STEP >= 8]
    if not usable:
        return 0.0

    def fit(shift: int) -> float:
        total = 0.0
        for k in usable:
            voice, tile = voices.loud[k][max(0, -shift):n - max(0, shift)], lit[k][max(0, shift):n - max(0, -shift)]
            if voice.std() and tile.std():
                total += float(np.corrcoef(voice, tile)[0, 1])
        return total / len(usable)

    shifts = range(round(TILE_SHIFTS[0] / _STEP), round(TILE_SHIFTS[1] / _STEP) + 1)
    fits = {shift: fit(shift) for shift in shifts}
    best = max(fits, key=lambda shift: fits[shift])
    return round(best * _STEP, 2) if fits[best] >= 0.35 and fits[best] - fits[0] >= 0.03 else 0.0


def settle_timeline(timeline: list[dict[str, Any]], mic: list[float], call: list[float]) -> tuple[list[dict[str, Any]], bool]:
    """(turns moved onto their voices, whether the tiles showed everyone).

    A mark lit for minutes is a monologue if that side was talking, else a
    broken marker, and dropped. "Showed everyone" is False when much of what the
    call track said had nobody's tile lit: someone is off screen, so the one
    other name we did see must not be given to every remote voice."""
    voices = _Voices(mic, call)

    def spoken(turn: dict[str, Any]) -> bool:
        start, end = turn.get("start_sec", 0.0), turn.get("end_sec", 0.0)
        if end - start <= STUCK_MARK_SECONDS:
            return True
        heard = voices.loud[_is_me(turn)][max(0, round(start / _STEP)):round(end / _STEP)]
        return bool(len(heard) and heard.mean() >= 0.4)

    turns = [t for t in timeline if spoken(t)]
    delay = tile_delay(turns, mic, call)
    turns = [{**t, "start_sec": max(0.0, t.get("start_sec", 0.0) - delay), "end_sec": t.get("end_sec", 0.0) - delay}
             for t in turns if t.get("end_sec", 0.0) > delay]
    remote = voices.loud[False]
    everyone = True
    if turns and remote.sum() * _STEP >= 10:
        unseen = float((remote & ~voices.lit(turns, pad=0.5)[False]).sum() / remote.sum())
        everyone = unseen <= 0.35
        print(f"[Local Pipeline] Tiles ran {delay:.1f}s behind the audio; {unseen:.0%} of the call's speech had no tile lit", flush=True)
    return turns, everyone


def read_tiles(folder: Path, audio_path: Path, part: int = 1) -> tuple[list[dict[str, Any]], bool]:
    """settle_timeline for one audio part. An import has a single track to
    compare with nothing, so its long marks are dropped unchecked."""
    timeline = load_accessibility_timeline(folder, part)
    if not timeline:
        return [], True
    levels = [track_levels(audio_path, i) for i in (0, 1)] if audio_stream_count(audio_path) == 2 else []
    if not all(levels) or not levels:
        return [t for t in timeline if t.get("end_sec", 0.0) - t.get("start_sec", 0.0) <= STUCK_MARK_SECONDS], True
    return settle_timeline(timeline, *levels)


def load_ax_participants(path: Path) -> list[str]:
    """Zoom/Meet participant roster extracted from UI tiles, filtered of bots & jargon."""
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, list):
            return []
        cleaned = []
        seen = set()
        for p in data:
            valid = clean_and_validate_participant(p)
            if valid and valid.lower() not in seen:
                seen.add(valid.lower())
                cleaned.append(valid)
        return cleaned
    except Exception:
        return []


def resolve_other_participant_name(participants: list[str]) -> Optional[str]:
    """When the Accessibility-derived roster lists exactly one person besides
    you, that's who guess_speaker_from_tracks' generic "Participant" bucket
    actually is — swap in their real name. Deliberately gives up (returns
    None, never a guess) for 0 or 2+ others, since audio-level comparison
    alone can't say *which* of several other people is talking."""
    self_name = db.get_setting("pending_self_name") or (db.get_person(db.get_self_person_id() or "") or {}).get("name")
    others = [p for p in participants if not same_person_name(p, self_name)]
    return others[0] if len(others) == 1 else None


def _guess_remote_speakers(folder: Path, segments: list[dict[str, Any]], roster: list[str], title: str, model) -> None:
    """`model`: the run's Text model (pipeline.text_model)."""
    import speaker_guess
    from .llm import UNTRUSTED

    self_name = db.get_setting("pending_self_name") or (db.get_person(db.get_self_person_id() or "") or {}).get("name")
    others = speaker_guess.other_participants(roster, self_name)
    if not any(s["speaker_id"] == speaker_guess.UNRESOLVED for s in segments) or not others:
        return
    _write_progress(folder, "identifying_speakers", "Working out who said what...", percent=48)
    def generate(prompt: str) -> str:
        return model.complete(prompt, system=UNTRUSTED, trace="speaker_guess", template=speaker_guess.INSTRUCTION)

    try:
        stats = speaker_guess.guess_speakers(segments, roster, self_name, title, generate=generate, model_id=model.model)
        print(f"[Local Pipeline] Speaker naming: {stats}", flush=True)
    except Exception as exc:  # naming is an enhancement; never fail the pipeline over it
        print(f"[Local Pipeline] Speaker naming skipped: {exc}", flush=True)


def attribute_speaker(start_sec: float, end_sec: float, timeline: list[dict[str, Any]], track_guess: Optional[str],
                      other_name: Optional[str] = None) -> tuple[Optional[str], Optional[str]]:
    """(speaker, source) for one segment, from two witnesses: the mic/call
    tracks say *you* or *someone else*, the call app's tiles say who. Source is
    "tiles" when the tiles decided, None when only the tracks did.

    - Tracks say someone else: the other person whose tile was lit most. Two
      people lit about equally long is not an answer, so it stays "Participant"
      (or the only other person's name).
    - Tracks say you: you, unless someone else's tile was lit for nearly all
      of the segment and yours, which does light in this Recording, stayed
      dark. That is the call playing through the speakers into the mic.
    - Tracks silent: whoever's tile was lit."""
    lit: dict[str, float] = {}
    own_tile_works = False
    for turn in timeline:
        name = turn.get("speaker_name")
        mine = _is_me(turn)
        own_tile_works = own_tile_works or mine
        overlap = min(end_sec, turn.get("end_sec", 0.0)) - max(start_sec, turn.get("start_sec", 0.0))
        if not name or overlap <= 0:
            continue
        key = "You" if mine else name
        lit[key] = lit.get(key, 0.0) + overlap
    duration = max(end_sec - start_sec, 0.01)
    enough = min(0.8, duration * 0.25)
    you = lit.pop("You", 0.0)
    ranked = sorted(lit.items(), key=lambda kv: -kv[1])
    other, longest = ranked[0] if ranked else (None, 0.0)
    runner_up = ranked[1][1] if len(ranked) > 1 else 0.0
    clear = other is not None and longest >= enough and runner_up < 0.7 * longest

    if track_guess == "You":
        leaked = clear and own_tile_works and you == 0 and longest >= 0.8 * duration
        return (other, "tiles") if leaked else ("You", None)
    if track_guess is None and you >= enough and you > longest:
        return "You", "tiles"
    if clear:
        return other, "tiles"
    return (other_name or track_guess, None) if track_guess else (None, None)


def guess_speaker_from_tracks(audio_path: Path, start_sec: float, end_sec: float, margin_db: float = 0.5) -> Optional[str]:
    """Distinguish "you" from "someone else" using the recording's own
    separate mic (track 0) and system-audio (track 1) tracks.
    Returns "You" when mic is active/dominant, or "Participant" when
    system audio is dominant."""
    mic_db = track_mean_volume(audio_path, 0, start_sec, end_sec)
    sys_db = track_mean_volume(audio_path, 1, start_sec, end_sec)
    if mic_db <= -55 and sys_db <= -55:
        return None
    if sys_db > mic_db + margin_db:
        return "Participant"
    if mic_db >= sys_db - margin_db:
        return "You"
    return "You"


# ---- who "You" is ----------------------------------------------------------
# Cora captures your microphone as track 0 and the call's audio as track 1;
# guess_speaker_from_tracks labels mic turns "You" (or your onboarding name
# when the tracks say nothing). So on a dual-track Recording the pipeline
# already knows which speaker you are; `identity` records it for export, MCP
# and a later Coaching, and the Recording never asks "Which speaker is you?".
# A single-track import cannot tell, and still asks (recording_stage).

MIC_TRACK = "mic_track"
BACKFILL_FLAG = "identity_backfill_mic_track_done"
PENDING_STATUSES = ("recording", "processing", "paused")


def _self_name() -> Optional[str]:
    return db.get_setting("pending_self_name") or (db.get_person(db.get_self_person_id() or "") or {}).get("name")


def mic_track_identity(speaker_ids, model: Optional[str] = None) -> dict[str, Any]:
    """The `identity` payload for a dual-track Recording: the speaker the mic
    track was attributed to ("You", else your onboarding name), or no
    speaker_id when you never spoke. Same shape as diarization.confirm_speaker."""
    import time
    ids = [i for i in speaker_ids if i]
    self_name = _self_name()
    speaker_id = "You" if "You" in ids else (self_name if self_name and self_name in ids else None)
    return {
        "identity": self_name or "You",
        "speaker_id": speaker_id,
        "confirmation_source": MIC_TRACK,
        "confirmed_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "diarization_model": model,
    }


def write_mic_track_identity(recording_id: str, diarization: dict[str, Any]) -> Optional[dict[str, Any]]:
    """Write the mic-track identity onto a dual-track Recording, unless you
    picked your speaker yourself (or voice matching did) and that speaker is
    still in the transcript. Returns what was written, or None."""
    current = db.get_recording_data(recording_id, "identity") or {}
    ids = {s.get("speaker_id") for s in diarization.get("segments") or []} | {
        s.get("speaker_id") for s in diarization.get("speakers") or []}
    if current.get("confirmation_source") not in (None, MIC_TRACK) and current.get("speaker_id") in ids:
        return None
    identity = mic_track_identity(sorted(i for i in ids if i), model=diarization.get("model"))
    db.update_recording_data(recording_id, "identity", identity)
    return identity


def _captured_dual_track(rec: dict[str, Any]) -> bool:
    """Was this Recording captured by Cora with both tracks? Asks the audio
    file when it is still there; after audio pruning, a live id from the
    capture session (meeting_<timestamp>) says Cora recorded it."""
    folder = Path(rec.get("folder_path") or "")
    audio = next((p for p in folder.glob("audio.*") if p.is_file()), None) if folder.is_dir() else None
    if audio is not None:
        count = audio_stream_count(audio)
        if count is not None:
            return count >= 2
    return str((rec.get("metadata") or {}).get("live_recording_id") or "").startswith("meeting_")


def backfill_mic_track_identity() -> int:
    """Once per Install (a settings flag): write the mic-track identity onto
    every processed dual-track Recording made before 0.4.5 that has none.
    Returns how many were written."""
    if db.get_setting(BACKFILL_FLAG):
        return 0
    written = 0
    for rec in db.get_all_recordings():
        identity = rec.get("identity") or {}
        if rec.get("status") in PENDING_STATUSES or not rec.get("diarization"):
            continue
        if identity.get("speaker_id") or identity.get("confirmation_source"):
            continue
        if not _captured_dual_track(rec):
            continue
        if write_mic_track_identity(rec["id"], rec["diarization"]) is not None:
            written += 1
    db.set_setting(BACKFILL_FLAG, True)
    return written
