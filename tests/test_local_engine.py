"""The on-device engines per chip (pipeline/local_engine.py), without loading a model."""
import sys
import types

import pytest

from pipeline import config, local_engine, text_model, transcribe


@pytest.fixture
def intel(monkeypatch):
    monkeypatch.setattr(local_engine.platform, "machine", lambda: "x86_64")


@pytest.fixture
def silicon(monkeypatch):
    monkeypatch.setattr(local_engine.platform, "machine", lambda: "arm64")


def test_a_saved_model_for_the_other_chip_is_not_used(intel, monkeypatch, tmp_path):
    saved = {"whisper_model_choice": "mlx-community/whisper-small-mlx", "liquid_model": "mlx-community/Qwen3-8B-4bit"}
    monkeypatch.setattr(config.db, "get_setting", lambda key, default=None: saved.get(key, default))
    monkeypatch.setattr(config, "LOCAL_LLM_MODEL_DEFAULT", local_engine.LLM_DEFAULT["cpu"])
    monkeypatch.setattr(config, "CONFIG_PATH", tmp_path / "none.json")
    assert config.resolve_whisper_model() == local_engine.SPEECH_DEFAULT
    assert config.resolve_llm_model() == "unsloth/Qwen3-4B-Instruct-2507-GGUF"


def test_an_update_does_not_make_anyone_download_a_new_speech_model(silicon, monkeypatch, tmp_path):
    monkeypatch.setattr(config.db, "get_setting", lambda key, default=None: default)
    monkeypatch.setattr(config, "CONFIG_PATH", tmp_path / "none.json")
    on_disk = {local_engine.MLX_WHISPER_FALLBACK}
    monkeypatch.setattr(config, "model_ready", lambda model_id: model_id in on_disk)
    assert config.resolve_whisper_model() == local_engine.MLX_WHISPER_FALLBACK
    on_disk.clear()
    assert config.resolve_whisper_model() == local_engine.SPEECH_DEFAULT


def test_compact_speech_models_run_on_both_chips(silicon):
    assert local_engine.backend() == "mlx"
    assert local_engine.speech_runs_here(local_engine.SPEECH_DEFAULT) and local_engine.speech_runs_here("someone/mlx-whisper")
    assert not local_engine.llm_runs_here("unsloth/Qwen3-4B-Instruct-2507-GGUF")
    assert isinstance(text_model._adapter("local_mlx", "mlx-community/Qwen3-8B-4bit", {}), text_model.MlxText)


def test_only_one_file_of_a_gguf_repo_is_downloaded():
    for model in local_engine.COMPACT + local_engine.CPU_LLM_MODELS:
        assert local_engine.download_patterns(model["id"]) == [local_engine.GGUF_FILES[model["id"]]]
    assert local_engine.download_patterns("mlx-community/whisper-small-mlx") is None


def test_a_whisper_prompt_becomes_a_vocabulary_list():
    prompt = "Meeting: Weekly. Attendees: Asha Verma, Ravi. Terms: Kubernetes, node.js."
    assert transcribe.prompt_terms(prompt) == ["Asha Verma", "Ravi", "Kubernetes", "node.js"]
    assert transcribe.prompt_terms("") == []


def test_words_become_lines_at_pauses_and_sentence_ends():
    words = [(0.0, 0.3, "So"), (0.3, 0.6, "we"), (0.6, 0.9, "ship"), (0.9, 1.2, "Friday."), (1.3, 1.6, "Okay"), (3.0, 3.4, "Next")]
    assert [(x["text"], x["start"]) for x in local_engine.lines_from_words(words)] == [("So we ship Friday.", 0.0), ("Okay", 1.3), ("Next", 3.0)]


def test_intel_notes_model(intel, monkeypatch, tmp_path):
    (tmp_path / "Qwen3-4B-Instruct-2507-Q4_K_M.gguf").write_bytes(b"x")

    class Llama:
        def __init__(self, model_path, **kw):
            assert model_path.endswith("Q4_K_M.gguf") and kw["n_gpu_layers"] == 0

        def create_chat_completion(self, messages, max_tokens, temperature):
            assert [m["role"] for m in messages] == ["system", "user"]
            return {"choices": [{"message": {"content": "notes"}, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 5, "completion_tokens": 1}}

        def tokenize(self, raw):
            return raw.split()

        def close(self):
            pass
    monkeypatch.setitem(sys.modules, "llama_cpp", types.SimpleNamespace(Llama=Llama))
    monkeypatch.setattr(local_engine, "_local_path", lambda model_id: tmp_path)
    adapter = text_model._adapter("local_mlx", "mlx-community/Qwen3-8B-4bit", {})
    assert adapter.model_id == text_model.LOCAL_DEFAULT or adapter.model_id == local_engine.LLM_DEFAULT["mlx"]
    assert adapter.complete("p", system="s", max_tokens=9, trace="t") == ("notes", {"input_tokens": 5, "output_tokens": 1, "finish_reason": "stop"})
    assert adapter.fits("a b c", 1000) and not adapter.fits("a " * 9000, 1000)
    adapter.close()


def test_a_clip_the_model_loops_on_keeps_its_text(monkeypatch, tmp_path):
    """One bad clip must not cost the whole Recording its transcript."""
    import sys
    import types
    import wave

    class Looped(Exception):
        partial_result = types.SimpleNamespace(words=[], text="hello there", language="en")
    monkeypatch.setitem(sys.modules, "transcribe_cpp", types.SimpleNamespace(OutputRepetition=Looped, OutputTruncated=Looped))

    def run(pcm):
        raise Looped
    model = types.SimpleNamespace(supports=lambda feature: False)
    monkeypatch.setattr(local_engine, "_load_speech", lambda model_id: (model, types.SimpleNamespace(run=run)))
    clip = tmp_path / "clip.wav"
    with wave.open(str(clip), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(16000)
        out.writeframes(bytes(32000))
    assert local_engine.transcribe_compact(clip, [], "m")["segments"] == [{"start": 0.0, "end": 1.0, "text": "hello there"}]
