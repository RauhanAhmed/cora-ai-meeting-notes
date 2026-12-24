"""Delete one meeting: its files go to the Trash, and everything Cora stored about it goes from its databases."""
from __future__ import annotations

import datetime as dt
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
    if folder.is_dir():
        trash = trash or Path.home() / ".Trash"
        trash.mkdir(exist_ok=True)
        target = trash / f"Cora {recording_id}"
        if target.exists():
            target = trash / f"Cora {recording_id} {dt.datetime.now():%H%M%S%f}"
        shutil.move(str(folder), str(target))   # first: if this fails, nothing is lost
    ids = [i for i in (recording_id, metadata.get("live_recording_id")) if i]
    with db.get_db() as conn:
        _forget(conn, ids)
        conn.execute("DELETE FROM recordings WHERE id = ?", (recording_id,))
        conn.commit()
    ai_trace.forget_recording(ids)
    for path in (DB_PATH, ai_trace.TRACE_DB):   # before the copy below, which would take leftovers with it
        db_safety.erase_leftovers(path)
    db_safety.forget_copies(DB_PATH)
    for live in ids[1:]:
        shutil.rmtree(INBOX_DIR / f"{live}_screenshots", ignore_errors=True)
