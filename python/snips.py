"""Snips: the parts of the screen the user captured during a Recording, each with its moment and the
text macOS read from it (on this Mac). The pictures never leave the Mac; the text is meeting text."""
from __future__ import annotations

import json
import re
import shutil
from pathlib import Path
from typing import Any, Optional

import db
from paths import INBOX_DIR, RECORDINGS_DIR

TEXT_MAX = 2000   # characters of one Snip that go to a notes model
_LINE = re.compile(r"^\[(\d+(?::\d+){1,2})")


def clock(seconds: Optional[float]) -> str:
    s = int(seconds or 0)
    return f"{s // 60:02d}:{s % 60:02d}"


def _seconds(stamp: str) -> float:
    total = 0.0
    for part in stamp.split(":"):
        total = total * 60 + float(part)
    return total


def load(recording_id: str) -> list[dict[str, Any]]:
    """[{at, timestamp, text, image}] in order. `at` is None for a picture whose moment was lost."""
    folder = RECORDINGS_DIR / recording_id
    found: dict[str, dict[str, Any]] = {}
    for entry in db.get_live_transcript_entries(recording_id):
        if entry.get("type") == "screenshot":
            image = entry.get("image_path") or f"entry-{entry['id']}"
            found[image] = {"at": entry.get("start_seconds"), "text": (entry.get("text") or "").strip(), "image": entry.get("image_path")}
    try:
        for slide in json.loads((folder / "slides_ocr.json").read_text()):   # older Recordings
            image = Path(str(slide.get("image_path") or slide.get("image") or "")).name
            found.setdefault(image or str(slide.get("timestamp")), {
                "at": _seconds(slide["timestamp"]) if re.fullmatch(r"\d+(:\d+){1,2}", str(slide.get("timestamp"))) else None,
                "text": str(slide.get("text") or "").strip(), "image": image or None})
    except (OSError, ValueError, AttributeError, TypeError):
        pass
    if (folder / "screenshots").is_dir():
        for picture in sorted((folder / "screenshots").glob("*.png")):
            if picture.name not in found:
                text = picture.with_suffix(".txt")
                found[picture.name] = {"at": None, "image": picture.name,
                                       "text": text.read_text(errors="replace").strip() if text.is_file() else ""}
    snips = sorted(found.values(), key=lambda s: (s["at"] is None, s["at"] or 0))
    return [{**s, "timestamp": clock(s["at"]) if s["at"] is not None else ""} for s in snips]


def for_prompt(snips: list[dict[str, Any]]) -> list[dict[str, str]]:
    """What a notes model is given: time and text only, without empty ones and repeats."""
    seen: set[str] = set()
    out = []
    for snip in snips:
        text = " ".join(str(snip.get("text") or "").split())[:TEXT_MAX]
        if text and text.lower() not in seen:
            seen.add(text.lower())
            out.append({"timestamp": snip.get("timestamp") or "", "text": text})
    return out


def weave(transcript: str, snips: list[dict[str, Any]]) -> str:
    """The transcript with each Snip's text at the moment it was taken, so that a long meeting read
    in parts keeps what was on screen beside what was said about it."""
    left = for_prompt(snips)
    if not left:
        return transcript
    timed = [s for s in left if s["timestamp"]]
    lines = []

    def line(snip: dict[str, str]) -> str:
        when = f"[{snip['timestamp']}] " if snip["timestamp"] else ""
        return f"{when}ON SCREEN (captured by the user): {snip['text']}"

    for spoken in transcript.splitlines():
        at = _LINE.match(spoken)
        while at and timed and _seconds(timed[0]["timestamp"]) < _seconds(at[1]):
            lines.append(line(timed.pop(0)))
        lines.append(spoken)
    return "\n".join(lines + [line(s) for s in timed] + [line(s) for s in left if not s["timestamp"]])


def markdown(recording_id: str) -> str:
    """The Snips section of an export, or "". Pictures stay in Cora; their text goes along."""
    lines = []
    for snip in load(recording_id):
        text = " ".join(snip["text"].split())
        lines.append(f"- **{snip['timestamp'] or 'During the call'}:** {text or '(a picture with no text)'}")
    return "## Snips\n\n" + "\n".join(lines) if lines else ""


def add(recording_id: str, *, at: Optional[float], text: Optional[str], image: Optional[str]) -> str:
    """Keep one Snip. The Recording may have been stopped and archived, or merged into its first part,
    while the user was still choosing an area. Returns the id of the Recording that holds it."""
    rec = db.get_recording(recording_id) or db.get_recording_by_live_id(recording_id)
    if not rec:
        raise FileNotFoundError(recording_id)
    held = rec["id"]
    image = Path(image).name if image else None
    if held != recording_id and image:
        source = INBOX_DIR / f"{recording_id}_screenshots"
        target = RECORDINGS_DIR / held / "screenshots"
        for name in (image, Path(image).stem + ".txt"):
            if (source / name).is_file():
                target.mkdir(parents=True, exist_ok=True)
                shutil.move(str(source / name), str(target / name))
        if source.is_dir() and not any(source.iterdir()):
            source.rmdir()
    db.add_live_transcript_entry(held, entry_type="screenshot", speaker_id=None, start_seconds=at, end_seconds=at,
                                 text=text, image_path=image)
    return held


def delete(recording_id: str, image: str) -> None:
    """Remove one Snip for good: the picture, its text and its place in the feed."""
    name = Path(image).name
    if not re.fullmatch(r"[A-Za-z0-9._-]+\.png", name):
        raise ValueError("Unknown snip")
    with db.get_db() as conn:
        conn.execute("DELETE FROM live_transcript_entries WHERE recording_id = ? AND type = 'screenshot' AND image_path = ?",
                     (recording_id, name))
        conn.commit()
    for folder in (INBOX_DIR / f"{recording_id}_screenshots", RECORDINGS_DIR / recording_id / "screenshots"):
        for file in (folder / name, folder / (Path(name).stem + ".txt")):
            file.unlink(missing_ok=True)
