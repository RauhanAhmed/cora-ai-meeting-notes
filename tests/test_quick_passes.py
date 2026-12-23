"""Small jobs around a Recording that used to cost seconds or memory for nothing."""
import sys
from types import SimpleNamespace

import pytest


def gemini(fail_on_thinking=False, error="thinking_level is not supported"):
    from pipeline.text_model import GeminiText
    seen = []

    def generate(**kw):
        seen.append(kw["config"])
        if fail_on_thinking and "thinking_config" in kw["config"]:
            raise ValueError(error)
        return SimpleNamespace(text="ok", usage_metadata=None)
    return GeminiText("gemini-3.8-flash", SimpleNamespace(models=SimpleNamespace(generate_content=generate))), seen


@pytest.mark.parametrize("trace, low", [("romanize", True), ("template.select", True), ("notes.chunk.0", False), ("guess_speakers", False)])
def test_only_mechanical_passes_ask_gemini_to_think_less(trace, low):
    model, seen = gemini()
    assert model.complete("x", system="", max_tokens=10, trace=trace)[0] == "ok"
    assert ("thinking_config" in seen[0]) == low


def test_a_model_that_refuses_the_thinking_setting_is_asked_again_without_it():
    model, seen = gemini(fail_on_thinking=True)
    assert model.complete("x", system="", max_tokens=10, trace="romanize")[0] == "ok"
    assert len(seen) == 2 and "thinking_config" not in seen[1]


def test_the_speech_model_is_given_back_but_never_during_a_run(monkeypatch):
    from pipeline import local_engine
    closed = []
    monkeypatch.setattr(local_engine, "_speech", ("m", SimpleNamespace(close=lambda: closed.append(local_engine._speech_lock.locked())), None))
    local_engine.release_speech()
    assert closed == [True] and local_engine._speech is None
    local_engine.release_speech()   # nothing loaded: nothing to do
    assert closed == [True]


def test_whispers_memory_is_given_back_too(monkeypatch):
    from pipeline import config, local_engine
    holder = SimpleNamespace(model="weights", model_path="m")
    monkeypatch.setitem(sys.modules, "mlx_whisper.transcribe", SimpleNamespace(ModelHolder=holder))
    monkeypatch.setattr(config, "_clear_mlx_cache", lambda: None)
    local_engine.release_speech()
    assert holder.model is None and holder.model_path is None


def test_the_cloud_project_is_read_without_starting_gcloud(tmp_path, monkeypatch):
    import credentials
    for name in ("GOOGLE_CLOUD_PROJECT", "CLOUDSDK_CORE_PROJECT", "GCLOUD_PROJECT", "CLOUDSDK_CONFIG", "CLOUDSDK_ACTIVE_CONFIG_NAME"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(credentials.Path, "home", lambda: tmp_path)
    monkeypatch.setattr(credentials.subprocess, "check_output", lambda *a, **k: pytest.fail("started a process"))
    assert credentials.detect_gcloud_project() is None
    folder = tmp_path / ".config/gcloud/configurations"
    folder.mkdir(parents=True)
    (folder.parent / "active_config").write_text("work\n")
    (folder / "config_work").write_text("[core]\naccount = a@example.com\nproject = demo-project\n")
    assert credentials.detect_gcloud_project() == "demo-project"
    (folder / "config_work").write_text("[compute]\nproject = elsewhere\n[core]\naccount = a@example.com\n")
    assert credentials.detect_gcloud_project() is None, "only [core] names the active project"


def test_a_format_apples_encoder_refuses_is_still_archived(tmp_path, monkeypatch):
    import shutil
    import subprocess

    import voice_memo_pipeline as vmp
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        pytest.skip("needs ffmpeg")
    src = tmp_path / "hi.mov"
    tone = "sine=frequency=440:sample_rate=96000:duration=1"
    subprocess.run([ffmpeg, "-v", "error", "-f", "lavfi", "-i", tone, "-f", "lavfi", "-i", tone, "-map", "0:a", "-map", "1:a",
                    "-c:a", "pcm_s16le", str(src)], check=True)
    assert vmp.clean_track_audio(src, tmp_path / "clean.mov") and vmp.audio_stream_count(tmp_path / "clean.mov") == 2
    assert vmp.build_playback_mix(src, tmp_path / "mix.m4a")
    broken = tmp_path / "broken.mov"
    assert not vmp._encode_aac(ffmpeg, ["-i", str(tmp_path / "missing.mov")], broken) and not broken.exists()
