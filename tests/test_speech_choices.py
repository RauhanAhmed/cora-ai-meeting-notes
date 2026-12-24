"""The recording bar's speech engines, speech and notes on different providers,
and the streaming live captions engine."""
import json
import re
import subprocess
import sys

import numpy as np
import pytest

import credentials
import db
import live_compact
import power
import live_whisper
import policy
import processing
from pipeline import text_model, transcriber


@pytest.fixture
def connected(monkeypatch):
    saved = {}
    monkeypatch.setattr(db, "get_setting", lambda key, default=None: saved.get(key, default))
    monkeypatch.setattr(db, "set_setting", lambda key, value: saved.__setitem__(key, value))
    ready = {"groq", "gemini"}
    monkeypatch.setattr(credentials, "get_public_status", lambda: {
        "notes_llm_provider": "groq", "presets": {p: {"configured": p in ready} for p in ("gemini", "groq", "openai", "anthropic")}})
    return saved


def test_choices_mark_the_current_engine_and_what_is_connected(connected):
    connected["processing_preferences"] = {"mode": "cloud", "transcription": "groq", "provider": "anthropic"}
    choices = {c["id"]: c for c in processing.speech_choices()}
    assert [c["id"] for c in choices.values() if c["current"]] == ["groq"]
    assert (choices["groq"]["ready"], choices["gemini"]["ready"], choices["openai"]["ready"]) == (True, True, False)
    assert any(c["local"] for c in choices.values())


def test_picking_an_engine_leaves_the_notes_provider_alone(connected):
    connected["processing_preferences"] = {"mode": "cloud", "transcription": "gemini", "provider": "gemini"}
    out = processing.choose_speech("groq")
    assert (out["transcription"], out["speech_provider"], out["provider"], out["mode"]) == ("openai_compatible", "groq", "gemini", "cloud")
    local = next(c["id"] for c in processing.speech_choices() if c["local"])
    out = processing.choose_speech(local)
    assert (out["transcription"], out["provider"], out["mode"]) == ("local", "gemini", "cloud")
    assert "speech_provider" not in out and connected["whisper_model_choice"] == local.split(":", 1)[1]


def test_an_engine_that_is_not_connected_is_refused(connected):
    for choice in ("openai", "nonsense", "local:someone/else"):
        with pytest.raises(ValueError):
            processing.choose_speech(choice)
    assert "processing_preferences" not in connected


def test_lockdown_offers_only_this_mac(connected, monkeypatch):
    monkeypatch.setattr(policy, "lockdown_enabled", lambda: True)
    assert all(c["local"] for c in processing.speech_choices())


def test_speech_goes_to_its_own_provider_with_a_model_it_has(connected, monkeypatch):
    connected["openai_asr_model"] = "whisper-1"  # saved while OpenAI transcribed
    monkeypatch.setattr(credentials, "provider_settings", lambda preset: {"api_key": "k-" + preset, "model": "", "base_url": ""})
    made = transcriber.transcriber(processing.validate({"mode": "cloud", "transcription": "groq", "provider": "anthropic"}))
    assert made.model == "whisper-large-v3"
    follows = processing.validate({"mode": "cloud", "transcription": "openai_compatible", "provider": "groq"})
    assert "speech_provider" not in follows and transcriber.transcriber(follows).model == "whisper-large-v3"
    assert "groq" in text_model.OPENAI_COMPATIBLE


def test_a_local_mode_never_sends_audio_out(connected):
    assert processing.validate({"mode": "local_light", "transcription": "groq"})["mode"] == "cloud"
    old = processing.validate({"mode": "local_light", "transcription": "openai_compatible", "provider": "local_mlx"})
    assert (old["mode"], old["speech_provider"]) == ("cloud", "openai")


def test_a_model_name_saved_for_one_provider_is_not_sent_to_another(connected, monkeypatch):
    monkeypatch.setattr(credentials, "provider_settings", lambda preset: {"api_key": "k", "model": "", "base_url": ""})
    connected.update(openai_asr_model="whisper-large-v3-turbo", openai_asr_model_for="groq")
    def model(name):
        return transcriber.transcriber(processing.validate({"mode": "cloud", "transcription": name, "provider": "gemini"})).model
    assert (model("groq"), model("openai")) == ("whisper-large-v3-turbo", "whisper-1")


class FakeStream:
    """Hears one more word per feed; the newest word is not final yet."""
    opened = []

    def __init__(self):
        self.words, self.closed = [], False
        FakeStream.opened.append(self)

    def feed(self, pcm):
        self.words.append(f"w{len(self.words)}")

    def committed(self):
        return " ".join(self.words)

    def finish(self):
        return " ".join([*self.words, "end."])

    def close(self):
        self.closed = True


def test_live_captions_stream_each_sound_once_and_only_grow(monkeypatch):
    FakeStream.opened = []
    monkeypatch.setattr(live_compact, "readable", lambda text: text)
    lines = []
    engine = live_compact.StreamLive("sys", FakeStream, lambda kind, payload: lines.append((kind, payload)))
    loud, quiet = np.full(live_whisper.CHUNK, 0.2, np.float32), np.zeros(live_whisper.CHUNK, np.float32)
    for chunk in [quiet] * 5 + [loud] * 30 + [quiet] * 8 + [loud] + [quiet] * 8 + [loud] * 10:
        engine.feed(chunk)
    engine.finish()
    finals = [p for kind, p in lines if kind == "LIVE_FINAL"]
    assert len(finals) == 2 and [p["seg"] for p in finals] == [0, 1]  # the 0.1 s click is not a line
    partials = [p["text"] for kind, p in lines if kind == "LIVE_PARTIAL" and p["seg"] == 0]
    assert partials and all(b.startswith(a) for a, b in zip(partials, [*partials[1:], finals[0]["text"]]))
    assert all(s.closed for s in FakeStream.opened)
    json.dumps(lines)


def both_tracks(frames, monkeypatch, behind=0.0):
    """run_both with a model that answers with what it was given; frames: [(track, level)] of 0.1 s."""
    monkeypatch.setattr(live_compact, "readable", lambda text: text)
    out, decoded = [], []

    class Stream:
        def feed(self, audio): pass
        def committed(self): return ""
        def finish(self): return "they speak"
        def close(self): pass

    def transcribe(audio):
        decoded.append(len(audio) / 16000)
        return "you speak"
    clock = [0.0]
    monkeypatch.setattr(live_compact.time, "monotonic", lambda: clock.__setitem__(0, clock[0] + behind) or clock[0])
    wave = np.sin(np.arange(1600) / 3).astype(np.float32) * 1.414
    code = live_compact.run_both([(t, wave * level) for t, level in frames], lambda: (Stream, transcribe), "m",
                                 lambda kind, payload: out.append((kind, payload)))
    return code, [(p["track"], p["text"]) for k, p in out if k == "LIVE_FINAL"], decoded, out


def test_one_engine_captions_both_sides_and_skips_the_loudspeakers_echo(monkeypatch):
    def turn(mic, call, n=20):
        return [f for _ in range(n) for f in (("sys", call), ("mic", mic))]
    quiet = turn(0.0001, 0.0001, 10)
    frames = turn(0.02, 0.1) + quiet          # they speak; the mic hears it: the echo's usual level is learned
    for _ in range(3):
        frames += turn(0.02, 0.1) + quiet     # echo again
    frames += turn(0.1, 0.0001) + quiet       # you speak
    code, finals, decoded, out = both_tracks(frames, monkeypatch)
    assert code == 0 and [k for k, _ in out[:2]] == ["LIVE_ENGINE"] * 2
    assert finals.count(("sys", "they speak")) == 4
    assert finals[-1] == ("mic", "you speak") and len(decoded) <= 2, "at most the first echo is decoded"


def test_captions_far_behind_jump_to_now(monkeypatch):
    talk = [("sys", 0.1)] * 30 + [("sys", 0.0001)] * 10
    assert both_tracks(talk, monkeypatch)[1] == [("sys", "they speak")]
    assert both_tracks(talk, monkeypatch, behind=20.0)[1] == [], "too old to be worth decoding"


def test_frames_from_the_recorder_are_split_by_track():
    import io
    samples = np.arange(2400, dtype=np.float32)
    frame = lambda tag, a: tag + b"\0\0\0" + (len(a) * 4).to_bytes(4, "little") + a.tobytes()  # noqa: E731
    got = list(live_compact.split_frames(io.BytesIO(frame(b"M", samples[:1000]) + frame(b"S", samples) + frame(b"M", samples[1000:]) + b"S\0")))
    assert [t for t, _ in got] == ["sys", "mic"] and np.array_equal(got[1][1], samples[:1600])


def test_captions_rest_while_the_mac_struggles():
    now, state = [0.0], [None]
    rest = power.Rest(lambda: state[0], lambda: now[0])
    seen = []
    for at, why in ((0, None), (5, "hot"), (10, "slowed"), (60, None), (69, None), (75, None), (90, None)):
        now[0], state[0] = at, why
        seen.append(rest.why())
    assert seen == [None, None, "slowed", "slowed", "slowed", None, None], "asked every 10 s; back after a minute of calm"


def test_what_counts_as_struggling(monkeypatch):
    fine = dict(heat=1, speed=100, battery=80, plugged_in=False)
    judge = lambda **change: power.judge(**{**fine, **change})  # noqa: E731
    assert judge() is None and judge(speed=None, battery=None) is None
    assert judge(speed=22) == "slowed" and judge(speed=75) is None
    assert judge(battery=20) == "low_battery" and judge(battery=20, plugged_in=True) is None
    assert judge(battery=3, plugged_in=True, speed=22) == "low_battery"
    assert judge(heat=2) == "hot"
    monkeypatch.delenv("CORA_STRAIN", raising=False)
    told = re.search(r"InternalBattery.*?(\d+)%", subprocess.run(["pmset", "-g", "batt"], capture_output=True, text=True).stdout) if sys.platform == "darwin" else None
    if told:
        assert abs(power.battery()[0] - int(told.group(1))) <= 1
    assert power.strain() in (None, "low_battery", "slowed", "hot")
    monkeypatch.setenv("CORA_STRAIN", "slowed")
    assert power.strain() == "slowed"


def test_a_resting_engine_decodes_nothing_and_says_so(monkeypatch):
    monkeypatch.setattr(live_compact, "readable", lambda text: text)
    reasons = iter([None] * 6 + ["slowed"] * 40 + [None] * 400)

    class Fake:
        def why(self): return next(reasons)
    fed, out, loads = [], [], []

    class Stream:
        def feed(self, audio): fed.append(len(audio))
        def committed(self): return ""
        def finish(self): return "later words"
        def close(self): pass
    wave = np.sin(np.arange(1600) / 3).astype(np.float32) * 0.2
    frames = [("sys", wave)] * 75 + [("sys", wave * 0.0001)] * 10
    assert live_compact.run_both(frames, lambda: loads.append(1) or (Stream, None), "m", lambda k, p: out.append((k, p)), rest=Fake()) == 0
    assert [(p["track"], p["state"], p.get("code")) for k, p in out if k == "LIVE_STATUS"] == [
        ("mic", "paused", "slowed"), ("sys", "paused", "slowed"), ("mic", "running", None), ("sys", "running", None)]
    final = [p for k, p in out if k == "LIVE_FINAL"]
    assert len(final) == 1 and final[0]["start"] >= 4.2, "times stay right after a rest"
    assert len(loads) == 2, "the model leaves memory while captions rest"


def test_captions_never_load_on_a_struggling_mac():
    class Fake:
        def why(self): return "low_battery"
    out = []
    frames = [("sys", np.zeros(1600, np.float32))] * 5
    assert live_compact.run_both(frames, lambda: 1 / 0, "m", lambda k, p: out.append((k, p)), rest=Fake()) == 0
    assert [(k, p["code"]) for k, p in out] == [("LIVE_STATUS", "low_battery")] * 2


def test_captions_that_rest_mid_sentence_keep_the_words_already_shown():
    lines = []
    engine = live_compact.StreamLive("sys", FakeStream, lambda kind, payload: lines.append((kind, payload)))
    wave = np.sin(np.arange(1600) / 3).astype(np.float32) * 0.2
    for _ in range(30):
        engine.feed(wave)
    shown = [p for k, p in lines if k == "LIVE_PARTIAL"][-1]
    engine.drop()
    kind, final = lines[-1]
    assert (kind, final["seg"], final["text"]) == ("LIVE_FINAL", shown["seg"], shown["text"])
    engine.drop()
    assert lines[-1] == (kind, final), "nothing open, nothing said"
    for _ in range(30):
        engine.feed(wave)
    after = [p for k, p in lines if k == "LIVE_PARTIAL"][-1]
    assert after["seg"] > shown["seg"] and after["start"] >= final["end"]
