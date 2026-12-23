"""A Recording being processed says so, whoever asked for it."""
import pytest

import active_runs


def test_a_second_request_for_the_same_recording_is_refused_and_the_first_frees_it():
    with active_runs.running("a"):
        assert active_runs.is_running("a")
        with active_runs.running("b"):
            pass
        with pytest.raises(active_runs.AlreadyProcessing):
            with active_runs.running("a"):
                pass
        assert active_runs.is_running("a")
    assert not active_runs.is_running("a")
    with pytest.raises(RuntimeError), active_runs.running("a"):
        raise RuntimeError
    assert not active_runs.is_running("a")


def test_an_archived_recording_shows_processing_while_its_run_is_on(tmp_path, monkeypatch):
    import db
    import paths
    from api import views
    folder = paths.RECORDINGS_DIR / "rec_active_1"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "audio.mov").write_bytes(b"x")
    db.init_db()
    db.create_recording("rec_active_1", str(folder), "T", "2026-12-23T10:00:00+05:30", 10, 1, {"live_recording_id": "meeting_1"})
    stage = lambda: next(r for r in views.dashboard_payload()["recordings"] if r["id"] == "rec_active_1")["analysis_stage"]  # noqa: E731
    try:
        assert stage() == "needs_diarization"
        with active_runs.running("rec_active_1"):
            assert stage() == "processing"
        assert stage() == "needs_diarization"
    finally:
        with db.get_db() as conn:
            conn.execute("delete from recordings where id='rec_active_1'")


def test_the_route_answers_a_double_click_as_busy():
    from api.processing_errors import classify
    status, body = classify(active_runs.AlreadyProcessing("x"))
    assert status == 409 and body["code"] == "busy" and "already being processed" in body["error"]
