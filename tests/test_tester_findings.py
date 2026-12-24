"""Findings of the full test pass of 24 December 2026, each with the case that showed it."""
from __future__ import annotations

import datetime as dt
import subprocess

import pytest


def test_levels_of_a_long_track_are_read_in_parts(tmp_path):
    from pipeline.audio import track_levels
    wav = tmp_path / "a.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=440:duration=150", "-ar", "8000", str(wav)], check=True)
    levels = track_levels(wav, 0)
    assert len(levels) == 1500 and max(levels) - min(levels) < 1
    assert track_levels(wav, 1) == [] and track_levels(tmp_path / "none.wav", 0) == []


@pytest.mark.parametrize("reply", [ValueError("not json"), ["a", "list"]])
def test_a_strange_speech_reply_is_one_failed_window_not_a_failed_recording(monkeypatch, tmp_path, reply):
    import requests
    from pipeline.gemini_asr import AsrCallError
    from pipeline.transcriber import OpenAICompatibleAudio

    class Reply:
        status_code = 200
        def raise_for_status(self): pass
        def json(self):
            if isinstance(reply, Exception):
                raise reply
            return reply
    monkeypatch.setattr(requests, "post", lambda *a, **k: Reply())
    clip = tmp_path / "c.flac"
    clip.write_bytes(b"x")
    with pytest.raises(AsrCallError):
        OpenAICompatibleAudio("https://speech.test/v1", "k", "m").window(clip, 1.0, "")


def test_rows_a_crash_left_behind_end_at_the_next_start(tmp_path):
    import db
    db.init_db()
    db.end_unreadable_recordings(tmp_path)   # rows other tests left
    now = dt.datetime.now(dt.timezone.utc)
    old, new = (now - dt.timedelta(hours=3)).isoformat(), now.isoformat()
    for name, status, at in (("meeting_gone", "recording", old), ("meeting_new", "recording", new), ("meeting_has_file", "paused", old), ("meeting_side", "processing", old)):
        db.create_pending_recording(name, name, at, status)
    (tmp_path / "meeting_has_file.mov").write_bytes(b"x")
    (tmp_path / "meeting_side_speakers.json").write_text("{}")
    assert db.end_unreadable_recordings(tmp_path) == 2
    rows = {r["id"]: r["status"] for r in (db.get_recording(n) for n in ("meeting_gone", "meeting_new", "meeting_has_file", "meeting_side"))}
    assert rows == {"meeting_gone": "failed", "meeting_new": "recording", "meeting_has_file": "paused", "meeting_side": "failed"}
    assert db.get_recording("meeting_gone")["metadata"]["processing_failure"]["code"] == "no_audio"


def test_log_bundles_go_to_https_only_and_without_keys_or_addresses():
    from api.routes.logs import _redact
    from api.routes.settings import _VALIDATORS
    check = _VALIDATORS["log_upload_url"]
    assert check(" https://logs.example.com/up ") == "https://logs.example.com/up" and check("") == ""
    for bad in ("http://logs.example.com", "file:///etc", 5):
        with pytest.raises(ValueError):
            check(bad)
    text = _redact('Bearer abc.def api_key="xyz123" AIza' + "a" * 35 + " sk-" + "b" * 30 + " someone@example.com 12:30 ok")
    assert "12:30 ok" in text
    for secret in ("abc.def", "xyz123", "AIza", "bbbb", "someone"):
        assert secret not in text


def test_an_empty_search_hands_over_nothing(monkeypatch):
    import mcp_server
    monkeypatch.setattr(mcp_server.db, "get_all_recordings", lambda: pytest.fail("read every meeting"))
    search = getattr(mcp_server.cora_search_meetings, "fn", mcp_server.cora_search_meetings)
    with pytest.raises(mcp_server.Unavailable):
        search("   ")


def test_a_recording_stopped_before_it_had_a_file_does_not_stay_on_processing(monkeypatch, tmp_path):
    import db
    import voice_memo_pipeline as vmp
    monkeypatch.setattr(vmp, "INBOX", tmp_path)
    monkeypatch.setattr(vmp, "ensure_layout", lambda: {})
    db.init_db()
    name = "meeting_2026-12-24T14-34-46-558Z"
    db.create_pending_recording(name, name, dt.datetime.now(dt.timezone.utc).isoformat(), "processing")
    assert vmp.archive_recording(name) == vmp.EXIT_NO_INPUT
    row = db.get_recording(name)
    assert row["status"] == "failed" and "before any sound" in row["metadata"]["processing_failure"]["message"]


def test_a_run_cut_off_by_a_quit_is_found_at_the_next_start_and_not_for_ever():
    import db
    db.init_db()
    def add(rec_id, diarization="{}"):
        with db.get_db() as conn:
            conn.execute("INSERT OR REPLACE INTO recordings (id, folder_path, recorded_at, metadata, diarization) "
                         "VALUES (?, '/x', ?, '{}', ?)", (rec_id, rec_id, diarization))
            conn.commit()
    for rec_id in ("run-b", "run-a", "run-ended", "run-unasked"):
        add(rec_id)
    add("run-has-transcript", '{"segments": [1]}')
    ours = lambda: [i for i in db.unfinished_runs() if i.startswith("run-")]
    db.mark_run("run-b")                  # archived, its turn had not come
    for rec_id in ("run-a", "run-ended", "run-has-transcript"):
        db.mark_run(rec_id)
        db.mark_run(rec_id, started=True)
    db.clear_run("run-ended")
    assert ours() == ["run-a", "run-b"]
    db.mark_run("run-a", started=True)
    assert ours() == ["run-a", "run-b"]
    db.mark_run("run-a", started=True)    # the third start that did not end
    assert ours() == ["run-b"]


def test_a_run_is_marked_only_while_it_runs_and_only_with_the_usual_choices(monkeypatch, tmp_path):
    import db
    from api.routes import recordings as routes
    db.init_db()
    seen = []
    monkeypatch.setattr(routes, "safe_folder", lambda rec_id: tmp_path / rec_id)
    monkeypatch.setattr(db, "mark_run", lambda rec_id, started=False: seen.append(("mark", rec_id, started)))
    monkeypatch.setattr(db, "clear_run", lambda rec_id: seen.append(("clear", rec_id)))
    def broken(*args):
        raise RuntimeError
    monkeypatch.setattr(routes, "_run_processing", broken)
    for path, extra in (("/api/process-recording", {}), ("/api/process-recording", {"processing": {"mode": "local"}}),
                        ("/api/process-recording", {"engine": "gemini"}), ("/api/local-process", {})):
        with pytest.raises(RuntimeError):
            routes._process_recording(None, path, {"id": "r1", **extra})
    assert seen == [("mark", "r1", True)] + [("clear", "r1")] * 4


def test_with_no_provider_connected_a_cloud_profile_runs_on_this_mac(monkeypatch):
    import credentials
    import db
    import policy
    import processing
    from pipeline import config, local_engine
    db.init_db()
    monkeypatch.setattr(policy, "lockdown_enabled", lambda: False)
    saved = dict(mode="cloud", transcription="gemini", provider="gemini", model="gemini-x")
    monkeypatch.setattr(processing, "preferences", lambda: processing.validate(saved))
    presets = {"gemini": {"configured": False}, "groq": {"configured": False}}
    monkeypatch.setattr(credentials, "get_public_status", lambda: {"presets": presets})
    monkeypatch.setattr(config, "resolve_llm_model", lambda: config.QUICK_NOTES)
    out = processing.resolve()
    assert (out["mode"], out["transcription"], out["provider"], out["model"]) == ("local_light", "local", "local_mlx", "")
    assert processing.notes_are_quick()
    assert "nemotron" in local_engine.SPEECH_DEFAULT
    assert processing.resolve({"mode": "cloud", "provider": "gemini", "transcription": "gemini"})["provider"] == "gemini"  # asked for by name
    presets["gemini"]["configured"] = True
    assert processing.resolve()["provider"] == "gemini" and not processing.notes_are_quick()


def test_a_hindi_line_is_labelled_hindi(fake_text, fake_transcriber):
    import shutil

    import paths
    from pipeline.runner import process_recording_local
    if not shutil.which("ffmpeg"):
        pytest.skip("needs ffmpeg")
    folder = paths.RECORDINGS_DIR / "two-languages"
    folder.mkdir(parents=True, exist_ok=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=duration=6", "-ac", "1", str(folder / "audio.m4a")], check=True)
    fake_transcriber.segments = [{"start": 0.0, "end": 2.0, "text": "Hello there."}, {"start": 2.5, "end": 5.0, "text": "कल की बैठक में सभी लोग आएं।"}]
    lines = process_recording_local(folder)["diarization"]["segments"]
    assert [s["language"] for s in lines] == ["en", "hi"]
