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
    monkeypatch.setattr(config, "PUBLIC_WHISPER_FALLBACK", local_engine.WHISPER_DEFAULT["cpu"])
    monkeypatch.setattr(config, "LOCAL_LLM_MODEL_DEFAULT", local_engine.LLM_DEFAULT["cpu"])
    monkeypatch.setattr(config, "CONFIG_PATH", tmp_path / "none.json")
    assert config.resolve_whisper_model() == "Systran/faster-whisper-small"
    assert config.resolve_llm_model() == "unsloth/Qwen3-4B-Instruct-2507-GGUF"


def test_apple_silicon_keeps_mlx_and_refuses_cpu_models(silicon):
    assert local_engine.backend() == "mlx"
    assert local_engine.runs_here("someone/their-own-mlx-model")
    assert not local_engine.runs_here("Systran/faster-whisper-small")
    assert isinstance(text_model._adapter("local_mlx", "mlx-community/Qwen3-8B-4bit", {}), text_model.MlxText)


def test_only_one_file_of_a_gguf_repo_is_downloaded():
    assert local_engine.download_patterns("unsloth/Qwen3-4B-Instruct-2507-GGUF") == ["Qwen3-4B-Instruct-2507-Q4_K_M.gguf"]
    assert local_engine.download_patterns("mlx-community/whisper-small-mlx") is None


def test_intel_transcription_returns_the_same_shape(intel, monkeypatch, tmp_path):
    seen = {}

    class Model:
        def __init__(self, path, **kw):
            seen.update(kw)

        def transcribe(self, audio, **kw):
            seen.update(kw)
            seg = types.SimpleNamespace(start=0.0, end=2.0, text=" the the the the plan", avg_logprob=-0.2, no_speech_prob=0.0,
                                        compression_ratio=1.0, temperature=0.0)
            return iter([seg]), types.SimpleNamespace(language="en")
    monkeypatch.setitem(sys.modules, "faster_whisper", types.SimpleNamespace(WhisperModel=Model))
    monkeypatch.setattr(local_engine, "_local_path", lambda model_id: tmp_path)
    monkeypatch.setattr(local_engine, "_whisper", None)
    monkeypatch.setattr(transcribe, "resolve_whisper_model", lambda: "Systran/faster-whisper-small")
    (tmp_path / "a.wav").write_bytes(b"")
    out = transcribe.transcribe_local_mlx(tmp_path / "a.wav", prompt="Asha Verma")
    assert out["segments"][0]["text"] == "the plan" and out["segments"][0]["end"] == 2.0
    assert (seen["device"], seen["compute_type"], seen["initial_prompt"]) == ("cpu", "int8", "Asha Verma")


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
