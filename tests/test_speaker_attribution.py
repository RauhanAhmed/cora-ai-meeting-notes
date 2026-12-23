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


def _call(delay, seconds=120):
    """Ravi and Asha alternate in uneven turns; tiles light `delay` s late."""
    mic, call, tiles, t, remote = [-90.0] * (seconds * 10), [-90.0] * (seconds * 10), [], 1.0, True
    lengths = [3, 7, 2, 9, 5, 4, 11, 6]
    for i in range(100):
        end = t + lengths[i % len(lengths)]
        if end + 3 > seconds:
            break
        track = call if remote else mic
        track[round(t * 10):round(end * 10)] = [-20.0] * (round(end * 10) - round(t * 10))
        tiles.append(turn("Ravi Kumar" if remote else "Asha Verma", t + delay, end + delay, is_self=not remote))
        t, remote = end + 1, not remote
    return tiles, mic, call


@pytest.mark.parametrize("delay", [0.0, 0.6, 1.3, 2.0])
def test_tile_delay_is_measured_from_the_recording(delay):
    assert speakers.tile_delay(*_call(delay)) == pytest.approx(delay, abs=0.15)


def test_no_delay_is_guessed_without_evidence():
    tiles, mic, call = _call(1.3)
    assert speakers.tile_delay([], mic, call) == 0.0
    assert speakers.tile_delay(tiles, mic[:100], call[:100]) == 0.0          # too short
    assert speakers.tile_delay(tiles, [-90.0] * 1200, [-90.0] * 1200) == 0.0  # silence
    assert speakers.tile_delay(tiles, [-90.0] * 1200, [-20.0] * 1200) == 0.0  # constant noise


def test_aligned_turns_move_onto_the_voice(monkeypatch, tmp_path):
    tiles, mic, call = _call(1.3)
    monkeypatch.setattr(speakers, "audio_stream_count", lambda p: 2)
    monkeypatch.setattr(speakers, "track_levels", lambda p, i: call if i else mic)
    assert speakers.align_timeline(tmp_path, tiles)[0]["start_sec"] == pytest.approx(1.0, abs=0.15)
    monkeypatch.setattr(speakers, "audio_stream_count", lambda p: 1)          # an import has no call track
    assert speakers.align_timeline(tmp_path, tiles) == tiles
