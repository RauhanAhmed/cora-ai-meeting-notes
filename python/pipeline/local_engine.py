"""Which on-device engines this Mac runs, and the Intel ones.

Apple Silicon: MLX (Metal) for Whisper and the notes model. Intel has no MLX, so
the same models run on the CPU in the formats made for it: Whisper through
CTranslate2 (faster-whisper) and Qwen3 through llama.cpp. Both load on first use
and import nothing at module level, so this file is safe to import anywhere.
"""
from __future__ import annotations

import gc
import importlib.util
import os
import platform
import subprocess
from functools import lru_cache
from pathlib import Path
from typing import Any

import ai_trace

MLX, CPU = "mlx", "cpu"
WHISPER_DEFAULT = {MLX: "mlx-community/whisper-small-mlx", CPU: "Systran/faster-whisper-small"}
LLM_DEFAULT = {MLX: "mlx-community/Qwen3-4B-Instruct-2507-4bit", CPU: "unsloth/Qwen3-4B-Instruct-2507-GGUF"}
# A GGUF repo holds the same model many times over; this is the one file to fetch.
GGUF_FILES = {"unsloth/Qwen3-4B-Instruct-2507-GGUF": "Qwen3-4B-Instruct-2507-Q4_K_M.gguf"}

CPU_WHISPER_MODELS = [
    {"id": "Systran/faster-whisper-small", "label": "Whisper small (recommended)", "approx_size_gb": 0.5,
     "tradeoff": "The best balance of speed and accuracy on an Intel Mac."},
    {"id": "Systran/faster-whisper-medium", "label": "Whisper medium", "approx_size_gb": 1.5,
     "tradeoff": "More accurate; about three times slower than small."},
    {"id": "Systran/faster-whisper-large-v3", "label": "Whisper large-v3", "approx_size_gb": 3.1,
     "tradeoff": "The most accurate; on an Intel Mac it can take longer than the call itself."},
]
CPU_LLM_MODELS = [
    {"id": LLM_DEFAULT[CPU], "label": "Qwen3 4B (recommended)", "approx_size_gb": 2.5,
     "tradeoff": "The same notes model Cora uses on Apple Silicon. Notes for a long call take several minutes on Intel."},
]
_CPU_IDS = {m["id"] for m in CPU_WHISPER_MODELS + CPU_LLM_MODELS}


def backend() -> str:
    return MLX if platform.machine() in ("arm64", "aarch64") else CPU


def installed() -> bool:
    """Whether this build carries the speech engine for this Mac."""
    return importlib.util.find_spec("mlx_whisper" if backend() == MLX else "faster_whisper") is not None


def runs_here(model_id: str) -> bool:
    """Whether a saved model choice is in this Mac's format: settings can come
    from a Mac with the other chip (Migration Assistant, a restored backup)."""
    path = Path(model_id).expanduser()
    if path.is_dir():
        cpu_format = (path / "model.bin").is_file() or any(path.glob("*.gguf"))
        return cpu_format == (backend() == CPU)
    return (model_id in _CPU_IDS) == (backend() == CPU)


def download_patterns(repo_id: str) -> list[str] | None:
    """The files to fetch from a repo; None for all of them."""
    return [GGUF_FILES[repo_id]] if repo_id in GGUF_FILES else None


@lru_cache(maxsize=1)
def threads() -> int:
    """Physical cores: a second thread per core slows these engines down."""
    try:
        return max(1, int(subprocess.check_output(["sysctl", "-n", "hw.physicalcpu"], text=True, timeout=2)))
    except (OSError, ValueError, subprocess.SubprocessError):
        return max(1, (os.cpu_count() or 2) // 2)


def _local_path(model_id: str) -> Path:
    from .config import _hf_snapshot_dir, model_ready
    path = Path(model_id).expanduser()
    if path.is_dir():
        return path
    if not model_ready(model_id):
        from huggingface_hub import snapshot_download
        return Path(snapshot_download(repo_id=model_id, allow_patterns=download_patterns(model_id)))
    return _hf_snapshot_dir(model_id)


# ---- Whisper on the CPU ------------------------------------------------------------

_whisper: tuple[str, Any] | None = None


def _load_whisper(model_id: str) -> Any:
    global _whisper
    if _whisper is None or _whisper[0] != model_id:
        from faster_whisper import WhisperModel
        release_whisper()
        with ai_trace.span("model_load", "whisper.load", provider="ctranslate2", model=model_id):
            _whisper = (model_id, WhisperModel(str(_local_path(model_id)), device="cpu", compute_type="int8", cpu_threads=threads()))
    return _whisper[1]


def release_whisper() -> None:
    global _whisper
    _whisper = None
    gc.collect()


def transcribe_cpu(audio_path: Path, prompt: str, model_id: str) -> dict[str, Any]:
    """The same decoding rules and result shape as mlx_whisper.transcribe in
    transcribe._whisper_transcribe."""
    segments, info = _load_whisper(model_id).transcribe(
        str(audio_path), language="en", initial_prompt=prompt or None, condition_on_previous_text=False,
        temperature=(0.0, 0.2, 0.4), compression_ratio_threshold=2.4, log_prob_threshold=-1.0,
        no_speech_threshold=0.5, word_timestamps=False)
    keep = ("start", "end", "text", "avg_logprob", "no_speech_prob", "compression_ratio", "temperature")
    out = [{k: getattr(seg, k) for k in keep} for seg in segments]
    return {"language": info.language, "text": "".join(seg["text"] for seg in out), "segments": out}


# ---- the notes model on the CPU ------------------------------------------------------

class LlamaText:
    """Text model adapter over llama.cpp; the CPU counterpart of text_model.MlxText."""
    trace_provider = "llama_cpp"
    CONTEXT = 8192

    def __init__(self, model_id: str) -> None:
        self.model_id = model_id
        self._model: Any = None

    def _load(self) -> Any:
        if self._model is None:
            from llama_cpp import Llama
            release_whisper()  # transcription is over; both together crowd a 16 GB Mac
            folder = _local_path(self.model_id)
            named = folder / GGUF_FILES.get(self.model_id, "")
            file = named if named.is_file() else next(iter(sorted(folder.glob("*.gguf"))), None)
            if file is None:
                raise FileNotFoundError(f"No GGUF model file for {self.model_id}")
            with ai_trace.span("model_load", "model.load", provider=self.trace_provider, model=self.model_id):
                self._model = Llama(model_path=str(file), n_ctx=self.CONTEXT, n_threads=threads(),
                                    n_threads_batch=threads(), n_gpu_layers=0, verbose=False)
        return self._model

    def complete(self, prompt: str, *, system: str, max_tokens: int, trace: str) -> tuple[str, dict[str, Any]]:
        messages = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": prompt}]
        reply = self._load().create_chat_completion(messages=messages, max_tokens=max_tokens, temperature=0.0)
        usage, choice = reply.get("usage") or {}, reply["choices"][0]
        return choice["message"].get("content") or "", {
            "input_tokens": usage.get("prompt_tokens"), "output_tokens": usage.get("completion_tokens"),
            "finish_reason": choice.get("finish_reason")}

    def fits(self, text: str, reserve: int) -> bool:
        # 64: the chat template around the prompt.
        return len(self._load().tokenize(text.encode("utf-8"))) + 64 + reserve <= self.CONTEXT

    def close(self) -> None:
        if self._model is not None:
            self._model.close()
            self._model = None
            gc.collect()
