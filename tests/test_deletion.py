"""Deleting a meeting removes all Cora holds about it, and only that."""
import sqlite3
import time

import active_runs
import ai_trace
import db
import db_safety
import deletion
import paths
import pytest


def make(name, **metadata):
    folder = paths.RECORDINGS_DIR / name
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "enhanced_notes.md").write_text("notes")
    db.create_recording(name, str(folder), name, "2026-12-25T10:00:00+00:00", 60, 1, {"live_recording_id": "live-" + name, **metadata})
    db.add_live_transcript_entry(name, entry_type="speech", speaker_id="You", start_seconds=1, end_seconds=2, text="secret words")
    ai_trace.record_correction(name, 0, "text", "a", "b", "00:00", "00:01", "m")
    with ai_trace._connect() as conn:
        conn.execute("INSERT OR REPLACE INTO runs (id, pipeline, recording_id, started_at) VALUES (?, 'p', ?, ?)", ("r-" + name, name, time.time()))
        conn.execute("INSERT OR REPLACE INTO spans (id, run_id, kind, name, started_at, input) VALUES (?, ?, 'llm', 'n', ?, 'secret words')",
                     ("s-" + name, "r-" + name, time.time()))
    return folder


def traces(name):
    with ai_trace._connect() as conn:
        return [conn.execute(q, (name,)).fetchone()[0] for q in (
            "SELECT count(*) FROM runs WHERE recording_id = ?", "SELECT count(*) FROM corrections WHERE recording_id = ?",
            "SELECT count(*) FROM spans WHERE run_id = 'r-' || ?")]


def test_a_deleted_meeting_is_gone_everywhere_and_its_neighbour_is_not(tmp_path):
    gone, stays = make("del-gone"), make("del-stays")
    deletion.delete_meeting("del-gone", trash=tmp_path)
    assert not gone.exists() and (tmp_path / "Cora del-gone" / "enhanced_notes.md").read_text() == "notes"
    assert db.get_recording("del-gone") is None and db.get_live_transcript_entries("del-gone") == [] and traces("del-gone") == [0, 0, 0]
    assert stays.is_dir() and db.get_recording("del-stays") and len(db.get_live_transcript_entries("del-stays")) == 1
    assert traces("del-stays") == [1, 1, 1]
    with pytest.raises(FileNotFoundError):
        deletion.delete_meeting("del-gone", trash=tmp_path)


def test_a_meeting_in_use_is_not_deleted(tmp_path):
    folder = make("del-busy")
    with active_runs.running("del-busy"), pytest.raises(ValueError):
        deletion.delete_meeting("del-busy", trash=tmp_path)
    make("del-added", continuation_status="recording")
    with pytest.raises(ValueError):
        deletion.delete_meeting("del-added", trash=tmp_path)
    assert folder.is_dir()


def test_a_deleted_folder_lets_go_of_its_meetings():
    make("del-filed", folder_id="ops")
    db.create_folder("ops", "Ops", "2026")
    db.delete_folder("ops")
    assert "folder_id" not in db.get_recording("del-filed")["metadata"]


def in_files(text):
    return [p.name for path in (paths.DB_PATH, ai_trace.TRACE_DB) for p in path.parent.glob(path.name + "*") if text.encode() in p.read_bytes()]


def test_deleted_text_cannot_be_dug_out_of_the_database_files(tmp_path):
    """SQLite only unlists what is deleted; the words stay in the file until something overwrites them."""
    make("del-raw")
    words = "lantern-budget-" * 2000
    db.add_live_transcript_entry("del-raw", entry_type="speech", speaker_id="You", start_seconds=3, end_seconds=4, text=words)
    old = sqlite3.connect(ai_trace.TRACE_DB)   # left by a version that did not overwrite, and still open elsewhere
    old.execute("PRAGMA secure_delete=OFF")
    old.execute("INSERT INTO spans (id, run_id, kind, name, started_at, input) VALUES ('s-old', 'r-old', 'llm', 'n', 1, ?)", (words,))
    old.commit()
    old.execute("DELETE FROM spans WHERE id = 's-old'")
    old.commit()
    assert len(in_files("lantern-budget-")) >= 2
    deletion.delete_meeting("del-raw", trash=tmp_path)
    assert in_files("lantern-budget-") == []
    old.close()


def test_a_busy_database_does_not_stop_the_deletion(tmp_path, monkeypatch, capsys):
    make("del-locked")

    def locked(*_args, **_kwargs):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(db_safety.sqlite3, "connect", locked)
    assert db_safety.erase_leftovers(paths.DB_PATH) is False and "could not clear" in capsys.readouterr().err
    monkeypatch.undo()
    monkeypatch.setattr(db_safety, "erase_leftovers", lambda _path: False)
    deletion.delete_meeting("del-locked", trash=tmp_path)
    assert db.get_recording("del-locked") is None


def test_the_recorders_originals_go_too_and_nothing_else_does(tmp_path):
    paths.INBOX_DIR.mkdir(parents=True, exist_ok=True)
    mine, part, other = "meeting_2026-12-25T10-00-00-000Z", "meeting_2026-12-25T11-00-00-000Z", "meeting_2026-12-25T12-00-00-000Z"
    memo = tmp_path / "memo.m4a"
    dropped = paths.INBOX_DIR / "call.m4a"
    gone = [paths.INBOX_DIR / n for n in (f"{mine}.mov", f"{mine}_speakers.json", f".{mine}.mov.corrupted", f"{part}.mov")] + [dropped]
    kept = [paths.INBOX_DIR / f"{other}.mov", paths.INBOX_DIR / "call_2.m4a", memo]
    for path in gone + kept:
        path.write_text("audio")
    make("del-orig", live_recording_id=mine, source_file=str(memo), merged_live_ids=[part], merged_sources=[str(dropped)])
    deletion.delete_meeting("del-orig", trash=tmp_path / "trash")
    assert [p for p in gone if p.exists()] == [] and all(p.exists() for p in kept)
    assert sorted(p.name for p in (tmp_path / "trash" / "Cora del-orig" / "original").iterdir()) == sorted(p.name for p in gone)
