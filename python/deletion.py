"""Delete one meeting: its files go to the Trash, and everything Cora stored about it goes from its databases."""
from __future__ import annotations

import datetime as dt
import re
import shutil
import sqlite3
from pathlib import Path

import active_runs
import ai_trace
import db
import db_safety
from paths import DB_PATH, INBOX_DIR, RECORDINGS_DIR

# Counts and timings without content, sent or waiting to be sent; and what was approved to leave this Mac.
KEPT = {"usage_events", "outbox_audit"}


def _forget(conn: sqlite3.Connection, ids: list[str]) -> None:
    marks = ",".join("?" * len(ids))
    for (table,) in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall():
        columns = {row[1] for row in conn.execute(f'PRAGMA table_info("{table}")')}
        if "recording_id" in columns and table not in KEPT:
            conn.execute(f'DELETE FROM "{table}" WHERE recording_id IN ({marks})', ids)


def _move(source: Path, folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / source.name
    if target.exists():
        target = folder / f"{dt.datetime.now():%H%M%S%f} {source.name}"
    shutil.move(str(source), str(target))


def _left_in_inbox(recording_id: str, metadata: dict) -> list[Path]:
    """What the recorder wrote for this meeting, and for any audio added to it: archiving copies the
    original out of the inbox, so it is still there."""
    inbox = INBOX_DIR.resolve()
    found = set()
    for source in [metadata.get("source_file"), *metadata.get("merged_sources", [])]:
        path = Path(source) if source else None
        if path and path.parent.resolve() == inbox:   # never a Voice Memo or other file of the user's
            found.add(path)
    for live in [recording_id, metadata.get("live_recording_id"), *metadata.get("merged_live_ids", [])]:
        if live and re.fullmatch(r"meeting_[0-9TZ-]+", live):   # the recorder's own names, safe to match on
            for pattern in (f"{live}.*", f"{live}_*", f".{live}.*"):
                found.update(INBOX_DIR.glob(pattern))
    return sorted(path for path in found if path.exists())


def delete_meeting(recording_id: str, trash: Path | None = None) -> None:
    rec = db.get_recording(recording_id)
    if not rec:
        raise FileNotFoundError(recording_id)
    if active_runs.is_running(recording_id) or rec.get("status") in ("recording", "paused", "processing"):
        raise ValueError("This meeting is still being recorded or processed. Delete it when that has finished.")
    metadata = rec.get("metadata") or {}
    if metadata.get("continuation_status"):
        raise ValueError("Audio is being added to this meeting. Delete it when that has finished.")
    for addition in db.additions_of([i for i in (recording_id, metadata.get("live_recording_id")) if i]):
        delete_meeting(addition, trash)   # recorded for this meeting, never merged into it
    folder = (RECORDINGS_DIR / recording_id).resolve()
    if folder.parent != RECORDINGS_DIR.resolve():
        raise ValueError("Invalid recording id")
    trash = trash or Path.home() / ".Trash"
    target = trash / f"Cora {recording_id}"
    if target.exists():
        target = trash / f"Cora {recording_id} {dt.datetime.now():%H%M%S%f}"
    if folder.is_dir():
        trash.mkdir(exist_ok=True)
        shutil.move(str(folder), str(target))   # first: if this fails, nothing is lost
    for source in _left_in_inbox(recording_id, metadata):
        _move(source, target / "original")
    ids = [i for i in (recording_id, metadata.get("live_recording_id")) if i]
    with db.get_db() as conn:
        _forget(conn, ids)
        conn.execute("DELETE FROM recordings WHERE id = ?", (recording_id,))
        conn.commit()
    ai_trace.forget_recording(ids)
    for path in (DB_PATH, ai_trace.TRACE_DB):   # before the copy below, which would take leftovers with it
        db_safety.erase_leftovers(path)
    db_safety.forget_copies(DB_PATH)
