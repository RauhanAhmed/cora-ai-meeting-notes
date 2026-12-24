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
    """Read once per tile mark: every line is compared with every mark, and your name is in the database."""
    if "me" not in turn:
        turn["me"] = _matches_me(turn)
    return turn["me"]


def _matches_me(turn: dict[str, Any]) -> bool:
    return bool(turn.get("is_self") or same_person_name(turn.get("speaker_name"), _self_name()))


def _plain(name: Optional[str]) -> str:
    return " ".join((name or "").lower().split())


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
    if remote.sum() * _STEP >= 10:
        unseen = float((remote & ~voices.lit(turns, pad=0.5)[False]).sum() / remote.sum())
        everyone = unseen <= 0.35
        print(f"[Local Pipeline] Tiles ran {delay:.1f}s behind the audio; {unseen:.0%} of the call's speech had no tile lit", flush=True)
    return turns, everyone


def both_track_levels(audio_path: Path) -> list[list[float]]:
    """[mic, call] loudness of a Recording Cora captured; [] for anything else."""
    levels = [track_levels(audio_path, i) for i in (0, 1)] if audio_stream_count(audio_path) == 2 else []
    return levels if all(levels) else []


def read_tiles(folder: Path, audio_path: Path, part: int = 1,
               levels: Optional[list[list[float]]] = None) -> tuple[list[dict[str, Any]], bool]:
    """settle_timeline for one audio part. An import has a single track to
    compare with nothing, so its long marks are dropped unchecked."""
    timeline = load_accessibility_timeline(folder, part)
    if not timeline:
        # A later part no tile was seen in may hold someone new: the names of the first part prove nothing.
        return [], part == 1 or not load_accessibility_timeline(folder)
    # Where the app marks your own tile, someone who shares your first name is not you.
    mine = {_plain(t.get("speaker_name")) for t in timeline if t.get("is_self")}
    if mine:
        mine.add(_plain(_self_name()))
        for t in timeline:
            t["me"] = bool(t.get("is_self")) or _plain(t.get("speaker_name")) in mine
    levels = both_track_levels(audio_path) if levels is None else levels
    if not levels:
        return [t for t in timeline if t.get("end_sec", 0.0) - t.get("start_sec", 0.0) <= STUCK_MARK_SECONDS], True
    return settle_timeline(timeline, *levels)


MIN_TURN_S = 1.0     # shorter than this is an "mm-hm" or a blink of a tile, not a turn
BLIP_S = 0.3         # a crackle or a flicker between two tracks
ECHO_FADE_DB = 3.0   # how fast the room goes quiet after the call does, per step
LATE_STEPS = 10      # how late a model may time a word, in steps
CLEAR_DB = 6.0       # one track this much louder than the other says who spoke


def track_sides(levels: list[list[float]]) -> list[Optional[str]]:
    """Who each 0.1 s belongs to by loudness: "me", "call", or None (silence, or
    both as loud). With the call on loudspeakers the mic hears it too, and its
    echo outlasts each word, so then the mic only counts when it is clearly louder
    than that echo would be. Loudspeakers show as a mic that is loud whenever the call is."""
    import numpy as np
    if not levels:
        return []
    n = min(map(len, levels))
    mic, call = (np.array(track[:n]) for track in levels)
    speaking = call > -45
    echo = speaking.sum() * _STEP >= 10 and float((mic[speaking] > -45).mean()) >= 0.6
    if echo:
        gain = float(np.median((mic - call)[speaking]))
        echo_db, now = np.empty(n), -100.0
        for i in range(n):
            now = echo_db[i] = max(call[i] + gain, now - ECHO_FADE_DB)
        me, them = (mic > -50) & (mic >= echo_db + CLEAR_DB), call > -50
    else:
        me, them = (mic > -50) & (mic >= call + CLEAR_DB), (call > -50) & (call >= mic + CLEAR_DB)
    return ["me" if m else "call" if c else None for m, c in zip(me, them)]


def side_of(sides: list[Optional[str]], start_sec: float, end_sec: float) -> Optional[str]:
    """guess_speaker_from_tracks for one line, from track_sides. A line in silence
    was said just before: speech models time short words up to a second late."""
    first = max(0, round(start_sec / _STEP))
    last = max(first + 1, round(end_sec / _STEP))
    heard = sides[first:last]
    if not any(heard):
        before = next((i for i in range(min(first, len(sides)) - 1, max(-1, first - LATE_STEPS - 1), -1) if sides[i]), None)
        heard = sides[max(0, before - 4):before + 1] if before is not None else []
    me, call = heard.count("me"), heard.count("call")
    return None if not me + call else "You" if me > call else "Participant"


def both_heard(sides: list[Optional[str]], start_sec: float, end_sec: float) -> bool:
    """A line about as much you as the call: two people at once, or your own voice
    coming back a second later through someone's loudspeaker."""
    heard = sides[max(0, round(start_sec / _STEP)):round(end_sec / _STEP)]
    me, call = heard.count("me"), heard.count("call")
    return min(me, call) >= 0.4 * (me + call) > 0


def louder_side(levels: list[list[float]], start_sec: float, end_sec: float) -> str:
    """The last word on a line too quiet for track_sides: the louder track's side."""
    first = max(0, round(start_sec / _STEP))
    mic, call = (track[first:max(first + 1, round(end_sec / _STEP))] for track in levels)
    return "Participant" if mic and call and max(call) > max(mic) else "You"


def voice_changes(timeline: list[dict[str, Any]], levels: list[list[float]]) -> list[float]:
    """The moments (seconds) one person stops and another takes over. The audio
    is cut there before it is transcribed, so no line holds two voices; a model's
    own word times can be over a second off, and some models have none.

    track_sides says you or the call; the one lit tile says who on the call, and
    decides when the tracks do not."""
    if not levels:
        return []
    mic, call = levels
    n = min(len(mic), len(call))
    names: list[set[str]] = [set() for _ in range(n)]
    for turn in timeline:
        who = "me" if _is_me(turn) else turn.get("speaker_name")
        for i in range(max(0, round(turn.get("start_sec", 0.0) / _STEP)), min(n, round(turn.get("end_sec", 0.0) / _STEP))):
            if who:
                names[i].add(who)

    sides = track_sides(levels)

    def voice(i: int) -> Optional[str]:
        if sides[i] == "me" or max(mic[i], call[i]) <= -50:
            return sides[i]
        lit = names[i] - {"me"} if sides[i] == "call" else names[i]
        return next(iter(lit)) if len(lit) == 1 else sides[i]

    spans: list[list[Any]] = []  # [voice, first step, last step, steps heard]
    for i in range(n):
        who = voice(i)
        if who is None:
            continue
        if spans and spans[-1][0] == who:
            spans[-1][2] = i
            spans[-1][3] += 1
        else:
            spans.append([who, i, i, 1])

    def settle(spans: list[list[Any]], shortest: float, pauses: bool = False) -> list[list[Any]]:
        """Drop spans heard for less than `shortest` (`pauses`: their own pauses counted), joining what they parted."""
        out: list[list[Any]] = []
        for who, first, last, heard in spans:
            previous = out[-1] if out else None
            if (last - first + 1 if pauses else heard) * _STEP < shortest - 1e-6:
                continue
            # "call" (someone there, no tile lit) goes with any person on the call.
            if previous and (previous[0] == who or "me" not in (previous[0], who) and "call" in (previous[0], who)):
                previous[0] = who if previous[0] == "call" else previous[0]
                previous[2] = last
                previous[3] += heard
            else:
                out.append([who, first, last, heard])
        return out

    # Blips first: one in the middle of a turn must not make two short halves of it.
    turns = settle(settle(settle(spans, BLIP_S), MIN_TURN_S / 2), MIN_TURN_S, pauses=True)

    cuts = []
    for before, after in zip(turns, turns[1:]):
        around = range(max(0, before[2] - 1), min(n, after[1] + 2))
        cuts.append(round(min(around, key=lambda i: max(mic[i], call[i])) * _STEP + _STEP / 2, 2))
    return cuts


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
        overrides = (db.get_recording_data(path.parent.name, "metadata") or {}).get("participant_overrides") or {}
        for p in data:
            valid = clean_and_validate_participant(p)
            fixed = overrides.get(p) or overrides.get(valid) or {}   # what the user hid or renamed on the page
            valid = None if fixed.get("hidden") else fixed.get("display_name") or valid
            if valid and valid.lower() not in seen:
                seen.add(valid.lower())
                cleaned.append(valid)
        return cleaned
    except Exception:
        return []


def roster_name(name: str, roster: list[str]) -> str:
    """A tile that shows "Ravi" is the one "Ravi Kumar" on the roster: one person, one name."""
    if len(name.split()) != 1:
        return name
    full = [p for p in roster if len(p.split()) > 1 and same_person_name(p, name)]
    return full[0] if len(full) == 1 else name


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
                      other_name: Optional[str] = None, both: bool = False) -> tuple[Optional[str], Optional[str]]:
    """(speaker, source) for one segment, from two witnesses: the mic/call
    tracks say *you* or *someone else*, the call app's tiles say who. Source is
    "tiles" when the tiles decided, None when only the tracks did.

    - Tracks say someone else: the other person whose tile was lit most. Two
      people lit about equally long is not an answer, so it stays "Participant"
      (or the only other person's name).
    - Tracks say you: you, unless someone else's tile was lit for most
      of the segment and yours, which does light in this Recording, stayed
      dark. That is the call playing through the speakers into the mic.
    - Tracks as much one as the other (`both`): you, if your tile was lit longest.
    - Tracks silent: whoever's tile was lit."""
    lit: dict[str, float] = {}
    for turn in timeline:
        starts, ends = turn.get("start_sec", 0.0), turn.get("end_sec", 0.0)
        if starts >= end_sec or ends <= start_sec or not turn.get("speaker_name"):
            continue
        key = "You" if _is_me(turn) else turn["speaker_name"]
        lit[key] = lit.get(key, 0.0) + min(end_sec, ends) - max(start_sec, starts)
    duration = max(end_sec - start_sec, 0.01)
    enough = min(0.8, duration * 0.25)
    you = lit.pop("You", 0.0)
    ranked = sorted(lit.items(), key=lambda kv: -kv[1])
    other, longest = ranked[0] if ranked else (None, 0.0)
    runner_up = ranked[1][1] if len(ranked) > 1 else 0.0
    clear = other is not None and longest >= enough and runner_up < 0.7 * longest

    if track_guess == "You":
        leaked = clear and you == 0 and longest >= 0.5 * duration and any(_is_me(turn) for turn in timeline)
        return (other, "tiles") if leaked else ("You", None)
    if (track_guess is None or both) and you >= enough and you > longest:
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
