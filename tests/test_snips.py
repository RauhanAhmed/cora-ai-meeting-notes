"""Snips: captured during a call, kept through archiving and merging, shown in the notes, used by the summary."""
import json

import db
import paths
import pytest
import snips
from pipeline.processing_notes import generate_notes

NOTES = {"title": "T", "overview": "O", "action_items_md": "- a", "decisions_md": "- d", "timeline_md": "- t",
         "open_questions_md": "- q", "key_entities_md": "- e"}


@pytest.fixture
def meeting(request):
    db.init_db()
    name = "snips-" + str(abs(hash(request.node.name)))[:8]
    folder = paths.RECORDINGS_DIR / name
    (folder / "screenshots").mkdir(parents=True, exist_ok=True)
    db.create_recording(name, str(folder), "Budget call", "2026-12-25T10:00:00+00:00", 60, 1, {"live_recording_id": "live-" + name})
    yield name, folder
    db.delete_recording(name)


def test_a_snip_is_kept_with_its_moment_even_when_the_call_was_archived_meanwhile(meeting):
    name, folder = meeting
    source = paths.INBOX_DIR / f"live-{name}_screenshots"
    source.mkdir(parents=True)
    (source / "slide_a.png").write_bytes(b"p")
    (source / "slide_a.txt").write_text("Budget 40k")
    assert snips.add("live-" + name, at=75, text="Budget 40k", image="slide_a.png") == name
    (folder / "screenshots" / "slide_b.png").write_bytes(b"p")   # its message never arrived
    (folder / "screenshots" / "slide_b.txt").write_text("Plan B")
    assert snips.load(name) == [{"at": 75, "timestamp": "01:15", "text": "Budget 40k", "image": "slide_a.png"},
                                {"at": None, "timestamp": "", "text": "Plan B", "image": "slide_b.png"}]
    assert (folder / "screenshots" / "slide_a.png").is_file() and not source.exists()
    snips.delete(name, "slide_a.png")
    assert [s["image"] for s in snips.load(name)] == ["slide_b.png"]
    assert not list((folder / "screenshots").glob("slide_a.*"))
    with pytest.raises(FileNotFoundError):
        snips.add("nobody", at=1, text="x", image=None)


def test_snips_stand_in_the_transcript_where_they_were_taken():
    talk = "[00:00 - 00:10] Asha: hello\n[00:20 - 00:30] You: look at this\n[01:00 - 01:10] Asha: fine"
    taken = [{"timestamp": "00:25", "text": "Budget  40k"}, {"timestamp": "02:00", "text": "Bye"},
             {"timestamp": "00:26", "text": "budget 40k"}, {"timestamp": "00:01", "text": ""}, {"timestamp": "", "text": "Lost"}]
    assert snips.weave(talk, taken).splitlines() == [
        "[00:00 - 00:10] Asha: hello", "[00:20 - 00:30] You: look at this",
        "[00:25] ON SCREEN (captured by the user): Budget 40k", "[01:00 - 01:10] Asha: fine",
        "[02:00] ON SCREEN (captured by the user): Bye", "ON SCREEN (captured by the user): Lost"]
    assert snips.weave(talk, []) == talk


@pytest.mark.parametrize("options", [
    {"provider": "openai", "model": "m", "template": "general", "mode": "cloud", "transcription": "local"},
    {"provider": "local_mlx", "model": "m", "template": "general", "mode": "local_light", "transcription": "local"}])
def test_the_summary_is_given_every_snip(fake_text, options):
    fake_text.reply = json.dumps(NOTES)
    taken = [{"timestamp": f"00:{n:02d}", "text": f"figure number {n}"} for n in range(1, 13)]
    generate_notes("[00:00 - 00:59] Asha: hello there", taken, [], options=options)
    asked = "\n".join(call["prompt"] for call in fake_text.calls)
    assert all(f"figure number {n}" in asked for n in range(1, 13))


def test_snips_are_in_the_export_the_page_and_mcp(meeting):
    import mcp_server
    import recording_export
    from api.views import snips_payload
    name, folder = meeting
    (folder / "enhanced_notes.md").write_text("## Overview\nAll good.\n")
    snips.add(name, at=65, text="Budget\n40k", image="slide_a.png")
    line = "- **01:05:** Budget 40k"
    assert line in recording_export.build(name, include_transcript=False)["markdown"]
    assert line in mcp_server.cora_get_enhanced_notes(name)
    assert snips_payload(name)[0]["image_url"] == f"/media-screenshot/{name}/slide_a.png"


def test_who_is_speaking_is_not_a_snip(meeting):
    from types import SimpleNamespace

    from api.routes.capture import post_api_recording_live_entry
    name, _ = meeting
    req = SimpleNamespace(send_json=lambda value: value)
    post_api_recording_live_entry(req, "", {"id": name, "type": "speaker_change", "speaker_id": "Ravi", "at_seconds": 1})
    post_api_recording_live_entry(req, "", {"id": name, "type": "screenshot", "at_seconds": 2, "text": "Budget", "image_path": "a.png"})
    assert [s["text"] for s in snips.load(name)] == ["Budget"]
    assert [(e["type"], e["speaker_id"]) for e in db.get_live_transcript_entries(name)] == [("speaker_change", "Ravi"), ("screenshot", None)]
