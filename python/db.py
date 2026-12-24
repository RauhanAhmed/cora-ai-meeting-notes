from __future__ import annotations

import datetime
import glob
import sqlite3
import json
import time
from typing import Any

import paths

DB_PATH = paths.DB_PATH

class _Connection(sqlite3.Connection):
    """`with get_db() as conn:` commits or rolls back, then closes. sqlite3 alone leaves it open."""

    def __exit__(self, *exc):
        try:
            return super().__exit__(*exc)
        finally:
            self.close()


def get_db():
    if not DB_PATH.parent.exists():  # fresh install: create the private data dir first
        paths.ensure_data_dir()
    conn = sqlite3.connect(DB_PATH, timeout=10.0, factory=_Connection)
    conn.row_factory = sqlite3.Row
    # WAL instead of the default rollback-journal mode: readers (the UI's
    # 2-4s polling) no longer block behind a writer (the archive/batch
    # pipelines, running as separate processes) mid-transaction — only
    # writer-vs-writer still serializes. A no-op after the first call since
    # WAL is a persistent per-database-file setting, not per-connection.
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA secure_delete=ON")  # what is deleted is overwritten, not only unlinked
    return conn

def hold_open():
    """For the service: closing the last connection makes SQLite fold its log into the file, which costs more than
    most requests. One that stays open and idle spares every request that. Keep the result."""
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.execute("SELECT count(*) FROM sqlite_master").fetchone()
    return conn


def init_db():
    with get_db() as conn:
        conn.execute('''
            CREATE TABLE IF NOT EXISTS recordings (
                id TEXT PRIMARY KEY,
                folder_path TEXT,
                title TEXT,
                recorded_at TEXT,
                duration_seconds REAL,
                size_bytes INTEGER,
                metadata JSON,
                diarization JSON,
                coaching JSON,
                delivery_metrics JSON,
                call_summary JSON,
                speaker_labels JSON,
                identity JSON
            )
        ''')
        try:
            conn.execute("ALTER TABLE recordings ADD COLUMN status TEXT")
        except sqlite3.OperationalError:
            pass  # column already exists
        try:
            conn.execute("ALTER TABLE recordings ADD COLUMN notes TEXT DEFAULT ''")
        except sqlite3.OperationalError:
            pass  # column already exists
        try:
            conn.execute("ALTER TABLE recordings ADD COLUMN summaries JSON DEFAULT '{}'")
        except sqlite3.OperationalError:
            pass  # column already exists
        conn.execute('''
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value JSON
            )
        ''')
        conn.execute('''
            CREATE TABLE IF NOT EXISTS people (
                id TEXT PRIMARY KEY,
                name TEXT,
                role TEXT,
                organization TEXT,
                tags JSON,
                is_self BOOLEAN DEFAULT 0,
                reference_clip_path TEXT,
                first_seen TEXT,
                last_seen TEXT,
                recordings_count INTEGER DEFAULT 0
            )
        ''')
        conn.execute('''
            CREATE TABLE IF NOT EXISTS speaker_matches (
                recording_id TEXT,
                speaker_id TEXT,
                person_id TEXT,
                confidence TEXT,
                confirmed BOOLEAN DEFAULT 0,
                PRIMARY KEY (recording_id, speaker_id)
            )
        ''')
        conn.execute('''
            CREATE TABLE IF NOT EXISTS todo_state (
                recording_id TEXT,
                item_index INTEGER,
                done BOOLEAN DEFAULT 0,
                done_at TEXT,
                PRIMARY KEY (recording_id, item_index)
            )
        ''')
        conn.execute('''
            CREATE TABLE IF NOT EXISTS vocabulary_terms (
                term TEXT PRIMARY KEY,
                weight INTEGER DEFAULT 1,
                source TEXT,
                first_seen TEXT,
                last_seen TEXT
            )
        ''')
        conn.execute('''
            CREATE TABLE IF NOT EXISTS folders (
                id TEXT PRIMARY KEY,
                name TEXT,
                created_at TEXT
            )
        ''')
        conn.execute('''
            CREATE TABLE IF NOT EXISTS live_transcript_entries (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                recording_id TEXT,
                type TEXT,
                speaker_id TEXT,
                start_seconds REAL,
                end_seconds REAL,
                text TEXT,
                image_path TEXT,
                created_at TEXT
            )
        ''')
        conn.execute('CREATE INDEX IF NOT EXISTS idx_live_transcript_recording ON live_transcript_entries(recording_id)')

        conn.execute('''
            CREATE TABLE IF NOT EXISTS training_pairs (
                id TEXT PRIMARY KEY,
                recording_id TEXT,
                pair_type TEXT,
                input_data JSON,
                expected_output JSON,
                metadata JSON,
                dataset_name TEXT DEFAULT 'whisper-hinglish-v2',
                synced_to_cloud BOOLEAN DEFAULT 0,
                created_at TEXT
            )
        ''')
        conn.execute('CREATE INDEX IF NOT EXISTS idx_training_pairs_dataset ON training_pairs(dataset_name)')
        conn.execute('CREATE INDEX IF NOT EXISTS idx_training_pairs_rec ON training_pairs(recording_id)')

        # Every OS notification Cora shows (recording started/ended,
        # processing failures, daily review, etc.) — notifications disappear
        # from Notification Center quickly, so this is the only durable
        # record of what happened and when, for diagnosing after the fact.
        conn.execute('''
            CREATE TABLE IF NOT EXISTS notifications (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                level TEXT DEFAULT 'info',
                title TEXT,
                body TEXT,
                recording_id TEXT,
                created_at TEXT
            )
        ''')
        conn.execute('CREATE INDEX IF NOT EXISTS idx_notifications_created ON notifications(created_at)')

        # Usage events (beta telemetry): written locally regardless of the
        # share toggle; sent_at is set once the sender delivered the row.
        # See python/usage_events.py.
        conn.execute('''
            CREATE TABLE IF NOT EXISTS usage_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at TEXT NOT NULL,
                name TEXT NOT NULL,
                payload TEXT NOT NULL,
                sent_at TEXT
            )
        ''')
        conn.execute('CREATE INDEX IF NOT EXISTS idx_usage_events_unsent ON usage_events(sent_at, id)')

        # Effort / Active time: counts of days not yet emitted, per action id;
        # the day's active minutes under '@active_min'. See python/activity.py.
        conn.execute('''
            CREATE TABLE IF NOT EXISTS ui_activity_counts (
                day TEXT NOT NULL,
                action TEXT NOT NULL,
                count INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (day, action)
            )
        ''')

        # Captured Recordings (beta): one row per Recording asked for, by a
        # rating or the sample; uploaded_at / dropped_at end it. See python/capture.py.
        conn.execute('''
            CREATE TABLE IF NOT EXISTS captures (
                recording_id TEXT PRIMARY KEY,
                reason TEXT NOT NULL,
                requested_at TEXT NOT NULL,
                uploaded_at TEXT,
                dropped_at TEXT
            )
        ''')

        # Feedback (beta): a thumbs up/down on a Recording, its notes, or Cora
        # overall (recording_id NULL for the Settings general message, whose
        # rating may be NULL);
        # reasons is a JSON list. See python/api/routes/beta.py.
        conn.execute('''
            CREATE TABLE IF NOT EXISTS feedback (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                recording_id TEXT,
                target TEXT NOT NULL,
                rating TEXT,
                reasons TEXT NOT NULL DEFAULT '[]',
                comment TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL
            )
        ''')
        # 0.4.5: a general message may have no rating. Tables made before
        # then declared rating NOT NULL; SQLite cannot drop a constraint in
        # place, so copy the rows into a table without it.
        if any(c[1] == "rating" and c[3] for c in conn.execute("PRAGMA table_info(feedback)").fetchall()):
            conn.executescript('''
                ALTER TABLE feedback RENAME TO feedback_rating_required;
                CREATE TABLE feedback (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    recording_id TEXT,
                    target TEXT NOT NULL,
                    rating TEXT,
                    reasons TEXT NOT NULL DEFAULT '[]',
                    comment TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL
                );
                INSERT INTO feedback (id, recording_id, target, rating, reasons, comment, created_at)
                    SELECT id, recording_id, target, rating, reasons, comment, created_at FROM feedback_rating_required;
                DROP TABLE feedback_rating_required;
            ''')
        conn.commit()


def log_notification(title: str, body: str, level: str = "info", recording_id: str | None = None) -> None:
    with get_db() as conn:
        conn.execute(
            "INSERT INTO notifications (level, title, body, recording_id, created_at) VALUES (?, ?, ?, ?, ?)",
            (level, title, body, recording_id, time.strftime("%Y-%m-%dT%H:%M:%S%z")),
        )
        conn.commit()


def get_notifications(limit: int = 200) -> list[dict[str, Any]]:
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM notifications ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
        return [dict(row) for row in rows]


def add_training_pair(pair_id: str, recording_id: str, pair_type: str, input_data: dict, expected_output: dict, metadata: dict = None, dataset_name: str = "whisper-hinglish-v2"):
    now_iso = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    with get_db() as conn:
        conn.execute('''
            INSERT OR REPLACE INTO training_pairs
            (id, recording_id, pair_type, input_data, expected_output, metadata, dataset_name, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ''', (pair_id, recording_id, pair_type, json.dumps(input_data), json.dumps(expected_output), json.dumps(metadata or {}), dataset_name, now_iso))
        conn.commit()


def get_training_pairs_count(dataset_name: str = None) -> int:
    with get_db() as conn:
        if dataset_name:
            row = conn.execute("SELECT COUNT(*) FROM training_pairs WHERE dataset_name = ?", (dataset_name,)).fetchone()
        else:
            row = conn.execute("SELECT COUNT(*) FROM training_pairs").fetchone()
        return row[0] if row else 0


def get_all_training_pairs(dataset_name: str = None) -> list[dict[str, Any]]:
    with get_db() as conn:
        if dataset_name:
            rows = conn.execute("SELECT * FROM training_pairs WHERE dataset_name = ? ORDER BY created_at DESC", (dataset_name,)).fetchall()
        else:
            rows = conn.execute("SELECT * FROM training_pairs ORDER BY created_at DESC").fetchall()
        result = []
        for r in rows:
            d = dict(r)
            d["input_data"] = json.loads(d["input_data"]) if d.get("input_data") else {}
            d["expected_output"] = json.loads(d["expected_output"]) if d.get("expected_output") else {}
            d["metadata"] = json.loads(d["metadata"]) if d.get("metadata") else {}
            result.append(d)
        return result

def get_setting(key, default=None):
    with get_db() as conn:
        row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        if row is None or row["value"] is None or row["value"] == "":
            return default
        value = row["value"]
        # The column's type affinity turns stored JSON numbers ("42") back
        # into SQLite integers/reals, so only strings still need decoding.
        return json.loads(value) if isinstance(value, str) else value

def set_setting(key, value):
    with get_db() as conn:
        conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", (key, json.dumps(value)))
        conn.commit()

# Runs that were cut off: a mark goes in when a Recording is archived for processing or its processing
# starts, and out when the run ends, well or not. What is left at the next start was cut off by a quit
# or a crash. The number counts starts, so a run that takes Cora down with it is not repeated for ever.
_RUN = "unfinished_run:"
MAX_RUN_STARTS = 3


def mark_run(recording_id, started=False):
    with get_db() as conn:
        conn.execute("INSERT INTO settings (key, value) VALUES (?, ?) "
                     "ON CONFLICT(key) DO UPDATE SET value = CAST(value AS INTEGER) + excluded.value",
                     (_RUN + recording_id, int(started)))
        conn.commit()


def clear_run(recording_id):
    with get_db() as conn:
        conn.execute("DELETE FROM settings WHERE key = ?", (_RUN + recording_id,))
        conn.commit()


def unfinished_runs():
    """Archived Recordings, oldest first, whose processing was cut off before it had a transcript."""
    with get_db() as conn:
        return [r["id"] for r in conn.execute(
            "SELECT r.id FROM settings s JOIN recordings r ON s.key = ? || r.id "
            "WHERE CAST(s.value AS INTEGER) < ? AND r.folder_path != '' "
            "AND COALESCE(r.diarization, '') IN ('', '{}', 'null') ORDER BY r.recorded_at", (_RUN, MAX_RUN_STARTS))]


def create_pending_recording(recording_id, source_stem, recorded_at, status, archetype=None, meeting_tool=None, continues_recording_id=None):
    """A live placeholder row, created the instant recording starts — before
    any folder/audio file exists. metadata carries source_stem so the
    archive step can find and retire it once the real row is created."""
    with get_db() as conn:
        meta = {"source_stem": source_stem}
        if archetype:
            meta["archetype"] = archetype
        if meeting_tool:
            meta["meeting_tool"] = meeting_tool
        if continues_recording_id:
            meta["continues_recording_id"] = continues_recording_id
        conn.execute('''
            INSERT OR REPLACE INTO recordings
            (id, folder_path, title, recorded_at, duration_seconds, size_bytes, metadata, diarization, coaching, delivery_metrics, call_summary, speaker_labels, identity, status)
            VALUES (?, '', '', ?, 0, 0, ?, '{}', '{}', '{}', '{}', '{}', '{}', ?)
        ''', (recording_id, recorded_at, json.dumps(meta), status))
        conn.commit()

def get_pending_recording(source_stem):
    with get_db() as conn:
        row = conn.execute(
            "SELECT * FROM recordings WHERE status IS NOT NULL AND json_extract(metadata, '$.source_stem') = ?",
            (source_stem,),
        ).fetchone()
        if row:
            d = dict(row)
            for k in ["metadata", "diarization", "coaching", "delivery_metrics", "call_summary", "speaker_labels", "identity", "summaries"]:
                d[k] = json.loads(d[k]) if d.get(k) else {}
            return d
        return None

def pending_recordings():
    """Every live row, also one being added to a meeting, which the meeting list leaves out."""
    with get_db() as conn:
        return [{"id": r["id"], "analysis_stage": r["status"]} for r in conn.execute(
            "SELECT id, status FROM recordings WHERE status IN ('recording', 'paused', 'processing')")]


def set_pending_recording_status(recording_id, status):
    with get_db() as conn:
        conn.execute("UPDATE recordings SET status = ? WHERE id = ?", (status, recording_id))
        conn.commit()


def set_processing_failure(recording_id, failure=None):
    """Record how this Recording's last processing run failed
    ({"code", "message", "at"}) and set its status to "failed" (the
    "Processing failed" Stage), or, with failure=None, clear both after a
    successful run. Stored on the Recording itself so the Stage survives a
    restart. A no-op for an id with no row."""
    with get_db() as conn:
        row = conn.execute("SELECT metadata, status FROM recordings WHERE id = ?", (recording_id,)).fetchone()
        if not row:
            return
        meta = json.loads(row["metadata"]) if row["metadata"] else {}
        if failure:
            meta["processing_failure"] = dict(failure)
            status = "failed"
        else:
            if "processing_failure" not in meta and row["status"] != "failed":
                return
            meta.pop("processing_failure", None)
            status = None if row["status"] == "failed" else row["status"]
        conn.execute("UPDATE recordings SET metadata = ?, status = ? WHERE id = ?", (json.dumps(meta), status, recording_id))
        if failure and meta.get("continues_recording_id"):
            _tell_parent(conn, meta["continues_recording_id"], recording_id, failure)
        conn.commit()


def _tell_parent(conn, parent_id, child_id, failure):
    """An addition to a meeting has no row of its own in the list: without this its meeting would say
    "Processing the added audio…" for good, and nobody could try the addition again."""
    row = conn.execute("SELECT id, metadata FROM recordings WHERE id = ? OR (folder_path != '' AND json_extract(metadata, '$.live_recording_id') = ?)",
                       (parent_id, parent_id)).fetchone()
    if not row:
        return
    meta = json.loads(row["metadata"]) if row["metadata"] else {}
    for key in ("continuation_status", "continuation_started_at", "continuation_child_id"):
        meta.pop(key, None)
    meta.setdefault("continuation_failures", {})[child_id] = {k: failure.get(k) for k in ("code", "message")}
    conn.execute("UPDATE recordings SET metadata = ? WHERE id = ?", (json.dumps(meta), row["id"]))


def additions_of(recording_ids):
    """Recordings waiting to be merged into one of these: being made, processed, or failed."""
    marks = ",".join("?" * len(recording_ids))
    with get_db() as conn:
        return [r["id"] for r in conn.execute(
            f"SELECT id FROM recordings WHERE json_extract(metadata, '$.continues_recording_id') IN ({marks})", list(recording_ids))]


UNREADABLE = "The audio of this recording could not be read, so there is nothing to transcribe."


NO_SOUND = "This recording ended before any sound was saved, so there is nothing to transcribe."


def set_audio_unreadable(recording_id, empty=False):
    """The recorder left no usable file: the placeholder row ends as failed, or it
    would say "Processing…" and keep the window reloading for good."""
    set_processing_failure(recording_id, {"code": "no_audio" if empty else "corrupted_audio", "message": NO_SOUND if empty else UNREADABLE,
                                          "at": datetime.datetime.now(datetime.timezone.utc).isoformat()})


def end_unreadable_recordings(inbox):
    """At start: rows left on "processing" though their file was set aside as unreadable, and rows a
    crash left without any file, an hour old or more (a recording just begun has no file yet)."""
    with get_db() as conn:
        waiting = [(r["id"], r["status"], r["recorded_at"]) for r in conn.execute(
            "SELECT id, status, recorded_at FROM recordings WHERE status IN ('processing', 'recording', 'paused') AND folder_path = ''")]
    ended = 0
    for recording_id, status, recorded_at in waiting:
        name = glob.escape(recording_id)
        if any(p.suffix.lower() not in (".json", ".jsonl", ".txt", ".log") for p in inbox.glob(f"{name}.*")):
            continue
        aside = list(inbox.glob(f".{name}.*.corrupted"))
        if not (aside and status == "processing") and not _older_than_an_hour(recorded_at):
            continue
        set_audio_unreadable(recording_id, empty=not any(p.stat().st_size for p in aside))
        ended += 1
    return ended


def _older_than_an_hour(recorded_at):
    try:
        then = datetime.datetime.fromisoformat(str(recorded_at).replace("Z", "+00:00")).astimezone()
    except ValueError:
        return False
    return (datetime.datetime.now().astimezone() - then).total_seconds() > 3600


def set_continuation_status(recording_id, status, child_id=None):
    """Marks a recording as having a live pause/resume or "continue this
    meeting" segment in flight (status: "recording" | "processing"), or
    clears it (status: None) once the segment is merged in. Written into
    metadata rather than the `status` column on purpose — `status` is what
    recording_item() uses to decide whether to show the bare "Recording in
    progress…" placeholder instead of the recording's real content
    (recordings.py / views.py), and the whole point here is a recording
    that already has real content (a finished meeting someone is adding
    more audio to) keeps showing that content, with this as an additive
    banner on top — not wiped back to a placeholder while the addition is
    in progress. child_id (the live segment's own recording id, a separate
    DB row) is stored alongside so the UI knows which id to fetch live
    playback for — the parent's own audio file doesn't change until the
    segment is merged in."""
    with get_db() as conn:
        row = conn.execute("SELECT metadata FROM recordings WHERE id = ?", (recording_id,)).fetchone()
        if not row:
            return
        meta = json.loads(row["metadata"]) if row["metadata"] else {}
        if status:
            meta["continuation_status"] = status
            meta.setdefault("continuation_started_at", time.strftime("%Y-%m-%dT%H:%M:%S%z"))
            if child_id:
                meta["continuation_child_id"] = child_id
        elif child_id:   # the user has seen that this addition failed
            meta.get("continuation_failures", {}).pop(child_id, None)
        else:
            meta.pop("continuation_status", None)
            meta.pop("continuation_started_at", None)
            meta.pop("continuation_child_id", None)
        conn.execute("UPDATE recordings SET metadata = ? WHERE id = ?", (json.dumps(meta), recording_id))
        conn.commit()

def retire_pending_recording(source_stem):
    """Delete the placeholder row (if any) once the real archived row for
    the same source file has been created."""
    with get_db() as conn:
        conn.execute(
            "DELETE FROM recordings WHERE status IS NOT NULL AND json_extract(metadata, '$.source_stem') = ?",
            (source_stem,),
        )
        conn.commit()

def add_live_transcript_entry(recording_id, entry_type, speaker_id=None, start_seconds=None, end_seconds=None, text=None, image_path=None, created_at=None):
    """Append one entry to a recording's live chat-style feed — either a
    'speech' turn (produced by the live-transcribe worker as it goes) or a
    'screenshot' card (added the moment a manual snap is OCR'd). Ordered by
    `id`, so entries render in the order they actually happened."""
    with get_db() as conn:
        conn.execute('''
            INSERT INTO live_transcript_entries
            (recording_id, type, speaker_id, start_seconds, end_seconds, text, image_path, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ''', (recording_id, entry_type, speaker_id, start_seconds, end_seconds, text, image_path, created_at or time.strftime("%Y-%m-%dT%H:%M:%S%z")))
        conn.commit()

def get_live_transcript_entries(recording_id):
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM live_transcript_entries WHERE recording_id = ? ORDER BY id ASC",
            (recording_id,),
        ).fetchall()
        return [dict(row) for row in rows]

def retag_live_transcript_entries(old_recording_id, new_recording_id):
    """Re-point a pending recording's live-feed entries at the real archived
    id once the recording is retired — otherwise they'd be orphaned under
    an id nothing references anymore."""
    with get_db() as conn:
        conn.execute(
            "UPDATE live_transcript_entries SET recording_id = ? WHERE recording_id = ?",
            (new_recording_id, old_recording_id),
        )
        conn.commit()

def delete_recording(recording_id):
    with get_db() as conn:
        conn.execute("DELETE FROM recordings WHERE id = ?", (recording_id,))
        conn.commit()

def create_recording(recording_id, folder_path, title, recorded_at, duration_seconds, size_bytes, metadata):
    with get_db() as conn:
        conn.execute('''
            INSERT OR REPLACE INTO recordings 
            (id, folder_path, title, recorded_at, duration_seconds, size_bytes, metadata, diarization, coaching, delivery_metrics, call_summary, speaker_labels, identity)
            VALUES (?, ?, ?, ?, ?, ?, ?, '{}', '{}', '{}', '{}', '{}', '{}')
        ''', (recording_id, folder_path, title, recorded_at, duration_seconds, size_bytes, json.dumps(metadata)))
        conn.commit()

def update_recording_title(recording_id: str, new_title: str) -> None:
    """Update title column and metadata.recording_name in SQLite."""
    with get_db() as conn:
        row = conn.execute("SELECT metadata FROM recordings WHERE id = ?", (recording_id,)).fetchone()
        meta = json.loads(row["metadata"]) if row and row["metadata"] else {}
        meta["recording_name"] = new_title
        meta["recording_name_source"] = "user"
        conn.execute(
            "UPDATE recordings SET title = ?, metadata = ? WHERE id = ?",
            (new_title, json.dumps(meta), recording_id)
        )
        conn.commit()

def update_recording_data(recording_id, field, data):
    allowed_fields = {"metadata", "diarization", "coaching", "delivery_metrics", "call_summary", "speaker_labels", "identity"}
    if field not in allowed_fields:
        raise ValueError(f"Invalid field: {field}")
    with get_db() as conn:
        conn.execute(f"UPDATE recordings SET {field} = ? WHERE id = ?", (json.dumps(data), recording_id))
        conn.commit()


def set_recording_metadata(recording_id, **fields):
    """Set top-level metadata keys on a Recording in one statement, so a
    concurrent read-modify-write of other keys is not lost. A no-op for an
    id with no row."""
    if not fields:
        return
    args = []
    for key, value in fields.items():
        args += [f"$.{key}", json.dumps(value)]
    pairs = ", ".join("?, json(?)" for _ in fields)
    with get_db() as conn:
        conn.execute(f"UPDATE recordings SET metadata = json_set(COALESCE(NULLIF(metadata, ''), '{{}}'), {pairs})"
                     " WHERE id = ?", (*args, recording_id))
        conn.commit()

def get_recording_data(recording_id, field):
    allowed_fields = {"metadata", "diarization", "coaching", "delivery_metrics", "call_summary", "speaker_labels", "identity"}
    if field not in allowed_fields:
        raise ValueError(f"Invalid field: {field}")
    with get_db() as conn:
        row = conn.execute(f"SELECT {field} FROM recordings WHERE id = ?", (recording_id,)).fetchone()
        if row and row[field]:
            return json.loads(row[field])
        return {}

def get_recording_by_live_id(live_id):
    """Resolve an archived recording by the id it was tracked under while
    still live (main.js's meeting_<timestamp>), for a UI that was polling
    that id before archiving replaced it with the real folder id."""
    with get_db() as conn:
        row = conn.execute(
            # status 'failed' is an archived Recording whose last run failed;
            # the Processing queue retries it by this live id.
            "SELECT * FROM recordings WHERE (status IS NULL OR status = 'failed') AND json_extract(metadata, '$.live_recording_id') = ?",
            (live_id,),
        ).fetchone()
        if row:
            d = dict(row)
            for k in ["metadata", "diarization", "coaching", "delivery_metrics", "call_summary", "speaker_labels", "identity", "summaries"]:
                d[k] = json.loads(d[k]) if d.get(k) else {}
            return d
        return None

def get_notes(recording_id):
    """Freeform user notes for a recording — plain text, not JSON, since it's
    edited directly (a notepad), not a structured record."""
    with get_db() as conn:
        row = conn.execute("SELECT notes FROM recordings WHERE id = ?", (recording_id,)).fetchone()
        return (row["notes"] or "") if row else ""

def update_notes(recording_id, text):
    with get_db() as conn:
        conn.execute("UPDATE recordings SET notes = ? WHERE id = ?", (text, recording_id))
        conn.commit()

def get_summaries(recording_id):
    """All saved summary variants for a recording, keyed by format name
    (e.g. 'executive', 'detailed_minutes', 'action_items_only')."""
    with get_db() as conn:
        row = conn.execute("SELECT summaries FROM recordings WHERE id = ?", (recording_id,)).fetchone()
        if row and row["summaries"]:
            return json.loads(row["summaries"])
        return {}

def get_summary(recording_id, format_name):
    return get_summaries(recording_id).get(format_name)

def update_summary(recording_id, format_name, data):
    """Save one summary variant without clobbering the others."""
    with get_db() as conn:
        current = get_summaries(recording_id)
        current[format_name] = data
        conn.execute("UPDATE recordings SET summaries = ? WHERE id = ?", (json.dumps(current), recording_id))
        conn.commit()

def get_all_recordings():
    with get_db() as conn:
        rows = conn.execute("SELECT * FROM recordings ORDER BY recorded_at DESC").fetchall()
        result = []
        for row in rows:
            d = dict(row)
            for k in ["metadata", "diarization", "coaching", "delivery_metrics", "call_summary", "speaker_labels", "identity", "summaries"]:
                d[k] = json.loads(d[k]) if d.get(k) else {}
            result.append(d)
        return result

def get_recording(recording_id):
    with get_db() as conn:
        row = conn.execute("SELECT * FROM recordings WHERE id = ?", (recording_id,)).fetchone()
        if row:
            d = dict(row)
            for k in ["metadata", "diarization", "coaching", "delivery_metrics", "call_summary", "speaker_labels", "identity", "summaries"]:
                d[k] = json.loads(d[k]) if d.get(k) else {}
            return d
        return None

def get_unprocessed_recording():
    with get_db() as conn:
        # Find recordings that have metadata but no diarization. status IS
        # NULL excludes live pending placeholder rows (status='recording' /
        # 'processing') — those aren't archived yet and have no folder on
        # disk, so returning one here sent /api/process-recording an id that
        # didn't exist (a real 400 seen in practice: the archive-watcher's
        # first pass queries this before the file is old enough to archive,
        # got back the still-live placeholder, and failed on a folder that
        # didn't exist yet).
        row = conn.execute("SELECT * FROM recordings WHERE status IS NULL AND json_extract(diarization, '$.model') IS NULL ORDER BY recorded_at DESC LIMIT 1").fetchone()
        if row:
            d = dict(row)
            for k in ["metadata", "diarization", "coaching", "delivery_metrics", "call_summary", "speaker_labels", "identity", "summaries"]:
                d[k] = json.loads(d[k]) if d.get(k) else {}
            return d
        return None

def get_person(person_id):
    with get_db() as conn:
        row = conn.execute("SELECT * FROM people WHERE id = ?", (person_id,)).fetchone()
        if row:
            d = dict(row)
            d["tags"] = json.loads(d["tags"]) if d.get("tags") else []
            return d
        return None

def get_self_person_id():
    with get_db() as conn:
        row = conn.execute("SELECT id FROM people WHERE is_self = 1").fetchone()
        return row["id"] if row else None

def upsert_person(person_id, name, role, organization, tags, is_self, reference_clip_path, first_seen, last_seen, recordings_count):
    with get_db() as conn:
        existing = conn.execute("SELECT is_self FROM people WHERE id = ?", (person_id,)).fetchone()
        final_is_self = int(is_self) if is_self is not None else (existing["is_self"] if existing else 0)
        
        # If this person is marked as self, unmark anyone else
        if final_is_self:
            conn.execute("UPDATE people SET is_self = 0")
            
        conn.execute('''
            INSERT INTO people (id, name, role, organization, tags, is_self, reference_clip_path, first_seen, last_seen, recordings_count)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                name=excluded.name,
                role=excluded.role,
                organization=excluded.organization,
                tags=excluded.tags,
                is_self=excluded.is_self,
                reference_clip_path=excluded.reference_clip_path,
                last_seen=excluded.last_seen,
                recordings_count=excluded.recordings_count
        ''', (person_id, name, role, organization, json.dumps(tags), final_is_self, reference_clip_path, first_seen, last_seen, recordings_count))
        conn.commit()

def get_recent_people(limit=8):
    with get_db() as conn:
        rows = conn.execute("SELECT * FROM people WHERE reference_clip_path IS NOT NULL ORDER BY last_seen DESC LIMIT ?", (limit,)).fetchall()
        result = []
        for row in rows:
            d = dict(row)
            d["tags"] = json.loads(d["tags"]) if d.get("tags") else []
            result.append(d)
        return result

def get_all_people():
    with get_db() as conn:
        rows = conn.execute("SELECT * FROM people ORDER BY last_seen DESC").fetchall()
        result = []
        for row in rows:
            d = dict(row)
            d["tags"] = json.loads(d["tags"]) if d.get("tags") else []
            d["recordings_count"] = conn.execute("SELECT COUNT(*) FROM speaker_matches WHERE person_id = ?", (d["id"],)).fetchone()[0]
            result.append(d)
        return result

def get_person_recordings(person_id):
    with get_db() as conn:
        rows = conn.execute('''
            SELECT r.id, r.title, r.recorded_at, m.speaker_id, m.confidence, m.confirmed
            FROM speaker_matches m JOIN recordings r ON r.id = m.recording_id
            WHERE m.person_id = ? ORDER BY r.recorded_at DESC
        ''', (person_id,)).fetchall()
        return [dict(row) for row in rows]

def delete_person(person_id):
    with get_db() as conn:
        conn.execute("DELETE FROM people WHERE id = ?", (person_id,))
        conn.commit()

def merge_people(primary_id, duplicate_id):
    with get_db() as conn:
        conn.execute(
            "UPDATE OR REPLACE speaker_matches SET person_id = ? WHERE person_id = ?",
            (primary_id, duplicate_id),
        )
        conn.execute("DELETE FROM people WHERE id = ?", (duplicate_id,))
        conn.commit()

def get_speaker_matches(recording_id):
    with get_db() as conn:
        if recording_id is None:
            return [dict(row) for row in conn.execute("SELECT * FROM speaker_matches").fetchall()]
        return [dict(row) for row in conn.execute("SELECT * FROM speaker_matches WHERE recording_id = ?", (recording_id,)).fetchall()]

def upsert_speaker_match(recording_id, speaker_id, person_id, confidence, confirmed):
    with get_db() as conn:
        conn.execute('''
            INSERT INTO speaker_matches (recording_id, speaker_id, person_id, confidence, confirmed)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(recording_id, speaker_id) DO UPDATE SET
                person_id=excluded.person_id,
                confidence=excluded.confidence,
                confirmed=excluded.confirmed
        ''', (recording_id, speaker_id, person_id, confidence, int(confirmed)))
        conn.commit()

def get_todo_states():
    with get_db() as conn:
        return [dict(row) for row in conn.execute("SELECT * FROM todo_state").fetchall()]

def set_todo_state(recording_id, item_index, done, done_at):
    with get_db() as conn:
        conn.execute('''
            INSERT INTO todo_state (recording_id, item_index, done, done_at) VALUES (?, ?, ?, ?)
            ON CONFLICT(recording_id, item_index) DO UPDATE SET done=excluded.done, done_at=excluded.done_at
        ''', (recording_id, int(item_index), int(bool(done)), done_at))
        conn.commit()

def upsert_vocabulary_term(term, source, now_iso):
    """Record or reinforce a transcription vocabulary term (a name, product, or
    system word worth biasing Whisper toward). Repeated sightings raise its
    weight, so terms that come up across many meetings surface first when a
    prompt has to be capped to a handful of terms."""
    with get_db() as conn:
        conn.execute('''
            INSERT INTO vocabulary_terms (term, weight, source, first_seen, last_seen)
            VALUES (?, 1, ?, ?, ?)
            ON CONFLICT(term) DO UPDATE SET
                weight = weight + 1,
                last_seen = excluded.last_seen
        ''', (term, source, now_iso, now_iso))
        conn.commit()

def get_vocabulary_terms(limit=40):
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM vocabulary_terms ORDER BY weight DESC, last_seen DESC LIMIT ?", (limit,)
        ).fetchall()
        return [dict(row) for row in rows]

def search_vocabulary_terms(query_words, limit=15):
    """Terms whose text overlaps a meeting title/context (e.g. shares a word
    with 'Univar renewal sync') get a relevance boost for that recording,
    on top of their general weight."""
    if not query_words:
        return []
    with get_db() as conn:
        clauses = " OR ".join(["term LIKE ?"] * len(query_words))
        params = [f"%{word}%" for word in query_words]
        rows = conn.execute(
            f"SELECT * FROM vocabulary_terms WHERE {clauses} ORDER BY weight DESC LIMIT ?",
            (*params, limit),
        ).fetchall()
        return [dict(row) for row in rows]

def delete_vocabulary_term(term):
    with get_db() as conn:
        conn.execute("DELETE FROM vocabulary_terms WHERE term = ?", (term,))
        conn.commit()

def merge_vocabulary_terms(primary, duplicate):
    """Fold duplicate's weight into primary and drop duplicate. The kept
    term's last_seen becomes whichever of the two is more recent."""
    with get_db() as conn:
        rows = {row["term"]: dict(row) for row in conn.execute(
            "SELECT * FROM vocabulary_terms WHERE term IN (?, ?)", (primary, duplicate)
        ).fetchall()}
        if primary not in rows or duplicate not in rows:
            raise ValueError("Both terms must exist")
        combined_weight = rows[primary]["weight"] + rows[duplicate]["weight"]
        last_seen = max(rows[primary]["last_seen"] or "", rows[duplicate]["last_seen"] or "")
        conn.execute(
            "UPDATE vocabulary_terms SET weight = ?, last_seen = ? WHERE term = ?",
            (combined_weight, last_seen, primary),
        )
        conn.execute("DELETE FROM vocabulary_terms WHERE term = ?", (duplicate,))
        conn.commit()

def create_folder(folder_id, name, created_at):
    with get_db() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO folders (id, name, created_at) VALUES (?, ?, ?)",
            (folder_id, name, created_at),
        )
        conn.commit()

def get_folders():
    with get_db() as conn:
        rows = conn.execute("SELECT * FROM folders ORDER BY name COLLATE NOCASE").fetchall()
        return [dict(row) for row in rows]

def delete_folder(folder_id):
    with get_db() as conn:
        conn.execute("DELETE FROM folders WHERE id = ?", (folder_id,))
        # Its meetings stay, unfiled: a new folder of the same name must not take them back.
        conn.execute("UPDATE recordings SET metadata = json_remove(metadata, '$.folder_id') "
                     "WHERE json_valid(metadata) AND json_extract(metadata, '$.folder_id') = ?", (folder_id,))
        conn.commit()

init_db()
