"""The recording bar's speech engines, speech and notes on different providers,
and the streaming live captions engine."""
import json

import numpy as np
import pytest

import credentials
import db
import live_compact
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
