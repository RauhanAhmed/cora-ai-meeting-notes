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
    mine_works = turn("Asha Verma", 1, 4, is_self=True)
    assert who([mine_works, turn("Ravi Kumar", 10, 19)], "You") == ("Ravi Kumar", "tiles")
    assert who([turn("Ravi Kumar", 10, 19)], "You") == ("You", None)  # an own tile that never lights proves nothing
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
    assert [t["speaker_name"] for t in speakers.read_tiles(tmp_path, tmp_path / "import.m4a")[0]] == ["Meera Iyer"]


def test_a_long_talk_keeps_its_name_but_a_stuck_mark_does_not():
    call = [-20.0] * 3000 + [-90.0] * 3000
    turns, _ = speakers.settle_timeline([turn("Ravi Kumar", 0, 300), turn("Meera Iyer", 310, 600)], [-90.0] * 6000, call)
    assert [t["speaker_name"] for t in turns] == ["Ravi Kumar"]


def test_the_only_other_name_is_not_given_to_people_off_screen():
    tiles, mic, call = _call(0.0)
    assert speakers.settle_timeline(tiles, mic, call)[1] is True
    half = [t for i, t in enumerate(t for t in tiles if not t["is_self"]) if i % 2] + [t for t in tiles if t["is_self"]]
    assert speakers.settle_timeline(half, mic, call)[1] is False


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


@pytest.mark.parametrize("delay", [-0.8, 0.0, 0.6, 1.3, 2.0])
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
    (tmp_path / "speakers_timeline_part2.json").write_text(json.dumps(tiles))
    monkeypatch.setattr(speakers, "audio_stream_count", lambda p: 2)
    monkeypatch.setattr(speakers, "track_levels", lambda p, i: call if i else mic)
    assert speakers.read_tiles(tmp_path, tmp_path, 2)[0][0]["start_sec"] == pytest.approx(1.0, abs=0.15)
    assert speakers.read_tiles(tmp_path, tmp_path) == ([], True)              # part 1 has no timeline here
    monkeypatch.setattr(speakers, "audio_stream_count", lambda p: 1)          # an import has no call track
    assert [{k: v for k, v in t.items() if k != "me"} for t in speakers.read_tiles(tmp_path, tmp_path, 2)[0]] == tiles


QUIET, LOUD = -80.0, -20.0


def track(*runs):
    """(level, seconds) runs as one loudness value per 0.1 s."""
    return [level for level, seconds in runs for _ in range(round(seconds * 10))]


def test_audio_is_cut_where_you_and_the_call_take_turns():
    mic = track((LOUD, 3), (QUIET, 0.4), (QUIET, 3))
    call = track((QUIET, 3), (QUIET, 0.4), (LOUD, 3))
    [cut] = speakers.voice_changes([], [mic, call])
    assert 3.0 <= cut <= 3.4


def test_two_people_on_the_call_are_cut_by_their_tiles():
    tiles = [turn("Meera Iyer", 0, 3), turn("Ravi Kumar", 3.1, 6)]
    [cut] = speakers.voice_changes(tiles, [track((QUIET, 6)), track((LOUD, 2.9), (QUIET, 0.2), (LOUD, 2.9))])
    assert 2.9 <= cut <= 3.1


def test_an_mm_hm_or_an_unlit_moment_is_not_a_change():
    mic = track((QUIET, 2), (LOUD, 0.5), (QUIET, 3.5))
    call = track((LOUD, 2), (QUIET, 0.5), (LOUD, 3.5))
    assert speakers.voice_changes([turn("Meera Iyer", 0, 4)], [mic, call]) == []
    assert speakers.voice_changes([], []) == []


def test_the_call_leaking_into_the_mic_is_left_to_the_tiles():
    """Both tracks about as loud: whichever is a hair louder says nothing."""
    mic = [-20.0 + (i % 2) for i in range(60)]
    call = [-20.0 + ((i + 1) % 2) for i in range(60)]
    assert speakers.voice_changes([], [mic, call]) == []
    assert len(speakers.voice_changes([turn("Meera Iyer", 0, 3), turn("Asha Verma", 3, 6)], [mic, call])) == 1


def test_the_call_on_loudspeakers_is_not_you():
    """The mic hears the call louder than the call track, and a moment longer."""
    call = track((LOUD, 12), (-100.0, 5))
    mic = track((-10.0, 12), (-16.0, 0.3), (QUIET, 0.7), (LOUD, 4))
    sides = speakers.track_sides([mic, call])
    assert speakers.side_of(sides, 0, 12) == "Participant" and "me" not in sides[:123]
    assert speakers.side_of(sides, 13, 17) == "You"
    assert speakers.side_of(sides, 12.4, 12.9) == "Participant", "the end of their echo, or their last word timed late"
    assert len(speakers.voice_changes([], [mic, call])) == 1


def test_talking_over_the_call_with_headphones_is_you():
    sides = speakers.track_sides([track((QUIET, 12), (-15.0, 3)), track((LOUD, 12), (-40.0, 3))])
    assert (speakers.side_of(sides, 0, 12), speakers.side_of(sides, 12, 15)) == ("Participant", "You")


def test_talking_over_the_loudspeakers_is_you():
    """Their echo sits level with the call; your own voice, next to the mic, stands clear of it."""
    call = track((LOUD, 20))
    mic = track((LOUD, 14), (LOUD + 12, 3), (LOUD, 3))
    sides = speakers.track_sides([mic, call])
    assert (speakers.side_of(sides, 0, 14), speakers.side_of(sides, 14, 17)) == ("Participant", "You")


def test_when_every_tile_mark_was_junk_the_others_were_not_all_seen(monkeypatch):
    call = track((LOUD, 400))
    turns, everyone = speakers.settle_timeline([turn("Asha Verma", 0, 400)], track((-100.0, 400)), call)
    assert turns == [] and everyone is False


def test_a_word_timed_late_goes_to_whoever_was_just_heard_and_a_silent_one_never_to_a_full_name():
    sides = [None] * 100 + ["call"] * 9 + [None] * 40
    assert speakers.side_of(sides, 11.2, 11.5) == "Participant", "speech models time short words late"
    assert speakers.side_of(sides, 12.5, 12.8) is None
    assert speakers.louder_side([[-70.0] * 20, [-60.0] * 20], 0.5, 1.0) == "Participant"
    assert speakers.louder_side([[-60.0] * 20, [-140.0] * 20], 0.5, 1.0) == "You"


def test_your_own_voice_coming_back_through_their_loudspeaker_is_still_you():
    sides = ["me"] * 9 + ["call"] * 9 + [None] * 4
    tiles = [{"speaker_name": "Me Myself", "is_self": True, "start_sec": 0.0, "end_sec": 2.2},
             {"speaker_name": "Ravi Nair", "is_self": False, "start_sec": 1.6, "end_sec": 9.0}]
    assert speakers.both_heard(sides, 0, 2.2) and speakers.side_of(sides, 0, 2.2) == "Participant"
    assert speakers.attribute_speaker(0, 2.2, tiles, "Participant", "Ravi Nair", True) == ("You", "tiles")
    assert speakers.attribute_speaker(0, 2.2, tiles[1:], "Participant", "Ravi Nair", True) == ("Ravi Nair", "tiles")
    assert not speakers.both_heard(["call"] * 20 + ["me"] * 3, 0, 2.3)


def test_your_name_is_looked_up_once_per_tile_mark_not_for_every_line(monkeypatch):
    asked = []
    monkeypatch.setattr(speakers, "_self_name", lambda: asked.append(1) or "Me Myself")
    tiles = [{"speaker_name": "Ravi Nair", "start_sec": i, "end_sec": i + 1.0} for i in range(50)]
    for line in range(50):
        assert speakers.attribute_speaker(line, line + 1.0, tiles, "Participant") == ("Ravi Nair", "tiles")
    assert len(asked) <= 50


def test_someone_who_shares_your_first_name_is_not_you(tmp_path, monkeypatch):
    monkeypatch.setattr(speakers, "_self_name", lambda: "Alex Tester")
    marks = [{"speaker_name": "Alex", "is_self": False, "start_sec": 0, "end_sec": 3},
             {"speaker_name": "Alex Tester", "is_self": True, "start_sec": 3, "end_sec": 6}]
    (tmp_path / "speakers_timeline.json").write_text(json.dumps(marks))
    monkeypatch.setattr(speakers, "settle_timeline", lambda timeline, *levels: (timeline, True))
    tiles, _ = speakers.read_tiles(tmp_path, tmp_path / "audio.mov", 1, [[-20.0], [-20.0]])
    assert [speakers._is_me(t) for t in tiles] == [False, True]
    (tmp_path / "speakers_timeline.json").write_text(json.dumps(marks[:1]))   # no tile marked as yours: the name decides
    tiles, _ = speakers.read_tiles(tmp_path, tmp_path / "audio.mov", 1, [[-20.0], [-20.0]])
    assert speakers._is_me(tiles[0])


def test_a_first_name_on_a_tile_is_the_one_full_name_on_the_roster():
    assert speakers.roster_name("Ravi", ["Ravi Kumar", "Meera Iyer"]) == "Ravi Kumar"
    assert speakers.roster_name("Ravi", ["Ravi Kumar", "Ravi Nair"]) == "Ravi"
    assert speakers.roster_name("Meera Iyer", ["Meera Iyer"]) == "Meera Iyer"


def test_names_hidden_or_renamed_on_the_page_stay_so_when_processed_again(tmp_path, monkeypatch):
    (tmp_path / "participants.json").write_text(json.dumps(["Ravi Kumar", "Meeting Room", "Meera Iyer"]))
    fixed = {"participant_overrides": {"Meeting Room": {"hidden": True}, "Meera Iyer": {"display_name": "Meera Shah"}}}
    monkeypatch.setattr(speakers.db, "get_recording_data", lambda *a: fixed)
    assert speakers.load_ax_participants(tmp_path / "participants.json") == ["Ravi Kumar", "Meera Shah"]


def test_a_quiet_you_on_loudspeakers_is_you_and_a_short_turn_with_a_pause_is_a_turn():
    call = track((LOUD, 12), (-100.0, 6))
    mic = track((-26.0, 12), (-100.0, 2), (-48.0, 4))
    assert speakers.side_of(speakers.track_sides([mic, call]), 14, 18) == "You"
    call = track((LOUD, 5), (-100.0, 1.2), (LOUD, 5))
    mic = track((-100.0, 5), (LOUD, 0.5), (-100.0, 0.2), (LOUD, 0.5), (-100.0, 5))
    assert len(speakers.voice_changes([], [mic, call])) == 2
