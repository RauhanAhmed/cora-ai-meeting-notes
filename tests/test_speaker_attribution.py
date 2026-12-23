"""attribute_speaker: the tracks say you or someone else, the tiles say who."""
import json

import pytest

from pipeline import speakers


@pytest.fixture(autouse=True)
def me(monkeypatch):
    monkeypatch.setattr(speakers, "_self_name", lambda: "Asha Verma")


def turn(name, start, end, **extra):
    return {"speaker_name": name, "start_sec": start, "end_sec": end, **extra}


def who(timeline, tracks, other=None, span=(10, 20)):
    return speakers.attribute_speaker(*span, timeline, tracks, other)


def test_remote_turn_takes_the_lit_tile():
    assert who([turn("Ravi Kumar", 11, 19), turn("Meera Iyer", 19, 20)], "Participant") == ("Ravi Kumar", "tiles")


def test_two_people_lit_alike_is_not_an_answer():
    lit = [turn("Ravi Kumar", 10, 16), turn("Meera Iyer", 14, 20)]
    assert who(lit, "Participant") == ("Participant", None)


def test_your_own_tile_never_names_a_remote_turn():
    assert who([turn("Asha Verma", 10, 20, is_self=True), turn("Ravi Kumar", 12, 18)], "Participant") == ("Ravi Kumar", "tiles")
    assert who([turn("Asha", 10, 20)], "Participant") == ("Participant", None)


def test_mic_turn_is_yours_unless_the_call_leaked_into_the_mic():
    assert who([turn("Ravi Kumar", 10, 12)], "You") == ("You", None)
    assert who([turn("Ravi Kumar", 10, 19)], "You") == ("Ravi Kumar", "tiles")
    assert who([turn("Ravi Kumar", 10, 19), turn("Asha Verma", 13, 15, is_self=True)], "You") == ("You", None)


def test_without_tiles_the_tracks_decide_as_before():
    assert who([], "Participant", "Ravi Kumar") == ("Ravi Kumar", None)
    assert who([], "Participant") == ("Participant", None)
    assert who([], "You") == ("You", None)
    assert who([], None) == (None, None)


def test_silent_tracks_take_the_lit_tile():
    assert who([turn("Asha Verma", 10, 20, is_self=True)], None) == ("You", "tiles")
    assert who([turn("Ravi Kumar", 10, 20)], None) == ("Ravi Kumar", "tiles")


def test_a_mark_stuck_on_is_ignored(tmp_path):
    (tmp_path / "speakers_timeline.json").write_text(json.dumps([turn("Ravi Kumar", 0, 900), turn("Meera Iyer", 5, 9)]))
    assert [t["speaker_name"] for t in speakers.load_accessibility_timeline(tmp_path)] == ["Meera Iyer"]
