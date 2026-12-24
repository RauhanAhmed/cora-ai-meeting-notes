"""Deleting a meeting removes all Cora holds about it, and only that."""
import time

import active_runs
import ai_trace
import db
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
