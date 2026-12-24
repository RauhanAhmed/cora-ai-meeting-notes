"""The on-device engines per chip (pipeline/local_engine.py), without loading a model."""
import os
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
    monkeypatch.setattr(config, "model_ready", lambda model_id: True)  # downloaded earlier
    assert config.resolve_llm_model() == "unsloth/Qwen3-4B-Instruct-2507-GGUF"
    monkeypatch.setattr(config, "model_ready", lambda model_id: False)
    assert config.resolve_llm_model() == config.QUICK_NOTES  # never downloaded by itself


def test_an_update_does_not_make_anyone_download_a_new_speech_model(silicon, monkeypatch, tmp_path):
    monkeypatch.setattr(config.db, "get_setting", lambda key, default=None: default)
    monkeypatch.setattr(config, "CONFIG_PATH", tmp_path / "none.json")
    on_disk = {local_engine.MLX_WHISPER_FALLBACK}
    monkeypatch.setattr(config, "model_ready", lambda model_id: model_id in on_disk)
    assert config.resolve_whisper_model() == local_engine.MLX_WHISPER_FALLBACK
    on_disk.clear()
    assert config.resolve_whisper_model() == local_engine.SPEECH_DEFAULT


def test_compact_speech_models_run_on_both_chips(silicon, monkeypatch):
    monkeypatch.setattr(config, "model_ready", lambda model_id: True)  # downloaded earlier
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
    monkeypatch.setattr(config, "model_ready", lambda model_id: True)  # downloaded earlier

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


FAKE_ENGINE = """
import os
class OutputTruncated(Exception):
    partial_result = None
class OutputRepetition(OutputTruncated): pass
def set_log_callback(cb): pass
class Word:
    def __init__(self, a, b, t): self.t0_ms, self.t1_ms, self.text = a, b, t
class Result:
    language, text, words = "hi", "namaste ji", [Word(100, 500, "namaste"), Word(500, 900, " ji ")]
class Session:
    def __init__(self, n): self.n = n
    def run(self, pcm, **kw):
        print("a library prints to stdout")
        if len(pcm) == 16000 * 2:
            exc = OutputRepetition(); exc.partial_result = Result(); exc.partial_result.words = []; exc.partial_result.text = "hello there"; raise exc
        if len(pcm) == 16000 * 3: raise MemoryError("private path")
        if len(pcm) == 16000 * 4: os._exit(9)
        r = Result(); r.text = f"{r.text} {self.n} {os.getpriority(os.PRIO_PROCESS, 0)}"; return r
class Model:
    def __init__(self, path): pass
    def session(self, n_threads): return Session(n_threads)
    def supports(self, what): return True
    def close(self): pass
"""


@pytest.fixture
def worker(tmp_path, monkeypatch):
    import wave
    (tmp_path / "transcribe_cpp.py").write_text(FAKE_ENGINE)
    monkeypatch.setenv("PYTHONPATH", f"{tmp_path}{os.pathsep}{os.environ.get('PYTHONPATH', '')}")
    monkeypatch.setattr(local_engine, "_gguf", lambda model_id: tmp_path / "m.gguf")

    def clip(seconds):
        path = tmp_path / f"{seconds}.wav"
        with wave.open(str(path), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(16000)
            w.writeframes(b"\0\0" * int(16000 * seconds))
        return path
    yield clip
    local_engine.release_speech()


def test_speech_runs_in_a_low_priority_process_that_is_kept_then_ended(worker, monkeypatch):
    first = local_engine.transcribe_compact(worker(1), ["Asha"], "m")
    assert first["segments"] == [{"start": 0.1, "end": 0.9, "text": "namaste ji"}] and first["language"] == "hi"
    threads, nice = first["text"].split()[-2:]
    assert int(threads) == local_engine.speech_threads() and int(nice) >= 10
    pid = local_engine._worker.pid
    monkeypatch.setattr("run_meter._call_live", True)
    assert local_engine.transcribe_compact(worker(1), [], "m")["text"].split()[-2] == "2"   # on a call: gentler
    assert local_engine._worker.pid == pid
    proc = local_engine._worker
    local_engine.release_speech()
    assert proc.poll() == 0 and local_engine._worker is None


def test_a_bad_clip_or_a_crash_does_not_end_transcription(worker, capsys):
    assert local_engine.transcribe_compact(worker(0.05), [], "m")["segments"] == []
    looped = local_engine.transcribe_compact(worker(2), [], "m")["segments"]
    assert looped == [{"start": 0.0, "end": 2.0, "text": "hello there"}], "what it had before looping is kept"
    assert "OutputRepetition" in capsys.readouterr().out
    with pytest.raises(RuntimeError, match="failed: MemoryError$"):
        local_engine.transcribe_compact(worker(3), [], "m")
    with pytest.raises(RuntimeError, match="stopped unexpectedly"):
        local_engine.transcribe_compact(worker(4), [], "m")
    assert local_engine.transcribe_compact(worker(1), [], "m")["segments"], "a new process takes over"


def test_a_clip_that_opens_with_silence_starts_its_first_line_on_the_speech():
    import numpy as np
    tone = lambda s: (np.sin(np.arange(int(s * 16000)) / 8) * 9000).astype("<i2").tobytes()
    quiet = lambda s: b"\0\0" * int(s * 16000)
    chime_then_speech = tone(1) + quiet(4) + tone(3)
    assert local_engine._speech_start(chime_then_speech, 5.6) == 5.0
    assert local_engine._speech_start(tone(3), 0.7) == 0.0
    assert local_engine._speech_start(quiet(3), 1.5) == 1.5 and local_engine._speech_start(b"", 0.0) == 0.0
