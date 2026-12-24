"""Faults found by stress testing every mode (2026-12)."""
import http.server
import json
import threading
from types import SimpleNamespace

import pytest

import transcript_edit
from pipeline import processing_notes, text_model
from pipeline.errors import ProviderNotConfiguredError
from pipeline.transcriber import OpenAICompatibleAudio

CLOUD = {"provider": "openai", "model": "m", "template": "general", "mode": "cloud", "transcription": "local"}
NOTES = {"title": "T", "overview": "O", "action_items_md": "- a", "decisions_md": "- d", "timeline_md": "- t",
         "open_questions_md": "- q", "key_entities_md": "- e"}


@pytest.fixture
def redirecting():
    """A server that passes every request on to another address, which records what reaches it."""
    reached = []

    class Target(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            reached.append(self.rfile.read(int(self.headers["Content-Length"])))
            self.send_response(200)
            self.end_headers()
        do_GET = lambda self: (reached.append(b"GET"), self.send_response(200), self.end_headers())  # noqa: E731
        log_message = lambda *a: None  # noqa: E731

    target = http.server.HTTPServer(("127.0.0.1", 0), Target)

    class Redirect(Target):
        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            self.do_GET()

        def do_GET(self):
            self.send_response(307)
            self.send_header("Location", f"http://127.0.0.1:{target.server_port}{self.path}")
            self.end_headers()

    first = http.server.HTTPServer(("127.0.0.1", 0), Redirect)
    for server in (first, target):
        threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{first.server_port}/v1", reached
    for server in (first, target):
        server.shutdown()
        server.server_close()


def test_meeting_text_audio_and_keys_never_follow_a_redirect(redirecting, tmp_path, monkeypatch):
    url, reached = redirecting
    with pytest.raises(ProviderNotConfiguredError):
        text_model.OpenAICompatibleText("custom", url, "k", "m").complete("the meeting", system="", max_tokens=5, trace="t")
    clip = tmp_path / "c.wav"
    clip.write_bytes(b"the audio")
    monkeypatch.setattr("ai_trace.file_fingerprint", lambda p: {})
    with pytest.raises(ProviderNotConfiguredError):
        OpenAICompatibleAudio(url, "k", "m").window(clip, 1.0, "")
    monkeypatch.setattr(text_model, "candidate_connection", lambda *a, **k: {"base_url": url, "api_key": "k"})
    with pytest.raises(text_model.ModelListError):
        text_model.list_models("custom")
    assert reached == []


@pytest.mark.parametrize("reason", ["length", "max_tokens", "MAX_TOKENS"])
def test_notes_cut_short_are_asked_for_again_with_more_room_and_never_pass_for_whole(monkeypatch, reason):
    asked = []

    class Adapter(text_model.FakeText):
        def complete(self, prompt, *, system, max_tokens, trace):
            asked.append(max_tokens)
            return json.dumps(NOTES), {"finish_reason": reason if len(asked) <= cut else "stop"}

    monkeypatch.setattr(text_model, "_adapter", lambda *a, **k: Adapter(), raising=False)
    model = lambda: SimpleNamespace(missing=False, local=False, model="m", stats={"finish_reason": None}, fits=lambda t, reserve: True)  # noqa: E731

    class Opened:
        def __init__(self, options): self.m, self.a = model(), Adapter()
        def __enter__(self):
            def complete(prompt, *, system, json, max_tokens, trace):
                text, stats = self.a.complete(prompt, system=system, max_tokens=max_tokens, trace=trace)
                self.m.stats.update(stats)
                return text
            self.m.complete = complete
            return self.m
        def __exit__(self, *a): return False

    monkeypatch.setattr(processing_notes, "text_model", Opened)
    for cut, note in ((1, False), (2, True)):
        asked.clear()
        notes = processing_notes.generate_notes("Asha: hello there", [], [], options=CLOUD)
        assert asked == [4096, 8192]
        assert ("cut these notes short" in notes["overview"]) is note


def seg(start, end, who, text, **more):
    return {"start": start, "end": end, "speaker_id": who, "speaker_name": who, "text": text, **more}


def test_corrections_survive_a_new_transcription():
    before = [seg("00:00", "00:04", "Asha", "Hello all", speaker_source="manual", speaker_role="participant"),
              seg("00:05", "00:09", "You", "Ship on Monday", text_source="manual", original_text="Sheep on Monday"),
              seg("00:10", "00:12", "You", "Kept words", text_source="manual", original_text="Old words"),
              seg("00:13", "00:15", "You", "Never touched")]
    after = [seg("00:00", "00:02", "Participant", "Hello"), seg("00:02", "00:04", "Participant", "all"),
             seg("00:05", "00:09", "You", "Sheep on Monday"), seg("00:10", "00:12", "You", "New words"), seg("00:13", "00:15", "Ravi", "x")]
    assert transcript_edit.carry_over(before, after) == (3, 1)
    assert [s["speaker_name"] for s in after] == ["Asha", "Asha", "You", "You", "Ravi"]
    assert [s["text"] for s in after] == ["Hello", "all", "Ship on Monday", "New words", "x"]
    assert after[2]["original_text"] == "Sheep on Monday"


def test_an_export_name_fits_what_macos_allows():
    import datetime as dt

    from recording_export import filename
    for title in ("बिलिंग पेज लॉन्च की चर्चा " * 8, "👩‍💻🚀" * 60, "a" * 300):
        name = filename(title, dt.datetime(2026, 12, 25))
        assert len(name.encode()) <= 210 and name.endswith(".md") and "\ufffd" not in name


def test_a_long_generated_title_is_shortened_not_replaced():
    from api.views import display_title
    title = display_title({}, {"title": "Quarterly planning for the garden festival and everything that has to be ready before spring", "overview": "Other"}, 2, None)
    assert title.startswith("Quarterly planning for the garden festival") and title.endswith("…") and len(title) <= 70


def test_an_import_never_says_everyone_is_you(monkeypatch, fake_text, fake_transcriber, tmp_path):
    import shutil
    import subprocess

    import db
    import paths
    from pipeline.runner import process_recording_local
    if not shutil.which("ffmpeg"):
        pytest.skip("needs ffmpeg")
    folder = paths.RECORDINGS_DIR / "an-import"
    folder.mkdir(parents=True, exist_ok=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=duration=4", "-ac", "1", str(folder / "audio.m4a")], check=True)
    db.create_pending_recording("an-import", "Import", "2026-12-25T10:00:00+00:00", "processing")
    fake_transcriber.segments = [{"start": 0.0, "end": 0.4, "text": "Hello there."}, {"start": 1.0, "end": 3.0, "text": "Hi, good to see you."}]
    fake_text.reply = json.dumps(NOTES)
    lines = process_recording_local(folder, options=CLOUD)["diarization"]["segments"]
    assert {s["speaker_name"] for s in lines} == {"Participant"}
    assert lines[0]["start"] == "00:00" and lines[0]["end"] == "00:01", "a short line still has a length"


def test_a_later_part_without_tiles_does_not_name_everyone_after_the_first_parts_guest(tmp_path):
    from pipeline import speakers
    (tmp_path / "speakers_timeline.json").write_text(json.dumps([{"speaker_name": "Ravi Kumar", "start_sec": 0, "end_sec": 3}]))
    assert speakers.read_tiles(tmp_path, tmp_path / "audio_part2.mov", 2, []) == ([], False)
    (tmp_path / "speakers_timeline.json").unlink()
    assert speakers.read_tiles(tmp_path, tmp_path / "audio_part2.mov", 2, []) == ([], True)


def test_cloud_mode_with_nothing_connected_keeps_speech_on_this_mac(monkeypatch):
    import credentials
    import processing
    monkeypatch.setattr(credentials, "get_public_status", lambda: {"presets": {}})
    assert processing.cloud_defaults()["transcription"] == "local"
