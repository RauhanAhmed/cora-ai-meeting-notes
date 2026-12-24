"""Which on-device models this Mac runs, and how the ones outside MLX are loaded.

Speech: compact multilingual models (COMPACT) through transcribe.cpp, on both
chips; on Apple Silicon also any MLX Whisper checkpoint (pipeline/transcribe.py).
Notes: MLX on Apple Silicon; on Intel, which MLX does not support, the same
Qwen3 4B through llama.cpp. Everything loads on first use and nothing heavy is
imported at module level, so this file is safe to import anywhere.
"""
from __future__ import annotations

import gc
import importlib.util
import os
import platform
import subprocess
import sys
import threading
from functools import lru_cache
from pathlib import Path
from typing import Any

import ai_trace

MLX, CPU = "mlx", "cpu"
LLM_DEFAULT = {MLX: "mlx-community/Qwen3-4B-Instruct-2507-4bit", CPU: "unsloth/Qwen3-4B-Instruct-2507-GGUF"}
CPU_LLM_MODELS = [
    {"id": LLM_DEFAULT[CPU], "label": "Qwen3 4B (recommended)", "approx_size_gb": 2.5,
     "tradeoff": "The same notes model Cora uses on Apple Silicon. On Intel, notes take far longer than the call itself; an AI provider you connect is much faster."},
]
# Repo -> the one file of it to use: a GGUF repo holds the same model many times over.
_NEMOTRON = "handy-computer/nemotron-3.5-asr-streaming-0.6b-gguf"
_COHERE = "handy-computer/cohere-transcribe-2.0-nano-gguf"
_QWEN = "handy-computer/Qwen3-ASR-0.6B-gguf"
_TURBO = "handy-computer/whisper-large-v3-turbo-gguf"
GGUF_FILES = {
    LLM_DEFAULT[CPU]: "Qwen3-4B-Instruct-2507-Q4_K_M.gguf",
    _NEMOTRON: "nemotron-3.5-asr-streaming-0.6b-Q4_K_M.gguf",
    _COHERE: "cohere-transcribe-2.0-nano-Q4_K_M.gguf",
    _QWEN: "Qwen3-ASR-0.6B-Q4_K_M.gguf",
    _TURBO: "whisper-large-v3-turbo-Q4_K_M.gguf",
}
COMPACT = [
    {"id": _NEMOTRON, "label": "Nemotron 3.5 (recommended)", "approx_size_gb": 0.5,
     "tradeoff": "About 30 languages including Hindi and mixed Hindi-English. Fast."},
    {"id": _COHERE, "label": "Cohere Transcribe 2 Nano", "approx_size_gb": 0.33,
     "tradeoff": "Smallest, fastest and most accurate for English-only meetings; 14 languages. No Hindi: it drops most of a mixed Hindi-English call."},
    {"id": _QWEN, "label": "Qwen3-ASR 0.6B", "approx_size_gb": 0.59,
     "tradeoff": "30 languages including Hindi. Much slower on Intel, and gives longer transcript lines."},
    {"id": _TURBO, "label": "Whisper large-v3 turbo", "approx_size_gb": 0.54,
     "tradeoff": "About 100 languages, for one the others lack. Poor with mixed Hindi-English, and slow on Intel."},
]
_COMPACT_IDS = {m["id"] for m in COMPACT}
SPEECH_DEFAULT = _NEMOTRON
MLX_WHISPER_FALLBACK = "mlx-community/whisper-small-mlx"  # the default up to 1.0.1


def backend() -> str:
    return MLX if platform.machine() in ("arm64", "aarch64") else CPU


def is_compact(model_id: str) -> bool:
    """Whether a speech model runs through transcribe.cpp rather than MLX."""
    path = Path(model_id).expanduser()
    return model_id in _COMPACT_IDS or path.suffix == ".gguf" or (path.is_dir() and any(path.glob("*.gguf")))


def installed(model_id: str) -> bool:
    """Whether this build carries the engine a speech model needs."""
    return importlib.util.find_spec("transcribe_cpp" if is_compact(model_id) else "mlx_whisper") is not None


def speech_runs_here(model_id: str) -> bool:
    """A saved choice can come from a Mac with the other chip (Migration
    Assistant, a restored backup): MLX models only run on Apple Silicon."""
    return is_compact(model_id) or backend() == MLX


def llm_runs_here(model_id: str) -> bool:
    path = Path(model_id).expanduser()
    gguf = model_id in GGUF_FILES or (path.is_dir() and any(path.glob("*.gguf")))
    return gguf == (backend() == CPU)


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


def _gguf(model_id: str) -> Path:
    path = Path(model_id).expanduser()
    if path.is_file():
        return path
    folder = _local_path(model_id)
    named = folder / GGUF_FILES.get(model_id, "")
    file = named if named.is_file() else next(iter(sorted(folder.glob("*.gguf"))), None)
    if file is None:
        raise FileNotFoundError(f"No GGUF model file for {model_id}")
    return file


# ---- compact speech models --------------------------------------------------------

_worker: Any = None              # speech_worker.py, kept between clips
_speech_lock = threading.Lock()  # one clip at a time

SENTENCE_PAUSE_S = 0.6
LINE_MAX_S = 12.0


def speech_threads() -> int:
    """Two while you are on a call or the Mac struggles, else half the cores, at most four: on a
    6-core Intel Mac, all six take twice the processor time of two, for 1.6x the speed."""
    import power
    import run_meter
    return 2 if run_meter.call_live() or power.strain() else min(4, max(2, threads() // 2))


def _ask_worker(ask: dict[str, Any]) -> dict[str, Any]:
    global _worker
    import json
    if _worker is None or _worker.poll() is not None:
        _worker = subprocess.Popen([sys.executable, str(Path(__file__).resolve().parents[1] / "speech_worker.py")],
                                   stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf-8")
    try:
        _worker.stdin.write(json.dumps(ask) + "\n")
        _worker.stdin.flush()
        line = _worker.stdout.readline()
    except OSError:
        line = ""
    if not line:
        _stop_worker()
        raise RuntimeError("The speech model stopped unexpectedly")
    reply = json.loads(line)
    if reply.get("error"):
        raise RuntimeError(f"The speech model failed: {reply['error']}")
    return reply


def _stop_worker() -> None:
    global _worker
    worker, _worker = _worker, None
    if worker is None:
        return
    try:
        worker.stdin.close()
        worker.wait(timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        worker.kill()
        worker.wait()
    worker.stdout.close()


def release_speech() -> None:
    """Give back the speech model's memory (about 1 GB) once a Recording is
    transcribed; loading it again takes about a second."""
    with _speech_lock:
        _stop_worker()
    whisper = sys.modules.get("mlx_whisper.transcribe")
    if whisper is not None and whisper.ModelHolder.model is not None:
        from .config import _clear_mlx_cache
        whisper.ModelHolder.model = whisper.ModelHolder.model_path = None
        gc.collect()
        _clear_mlx_cache()


def transcribe_compact(audio_path: Path, terms: list[str], model_id: str) -> dict[str, Any]:
    """One 16 kHz mono WAV clip -> the result shape of mlx_whisper.transcribe.
    The language is detected."""
    import wave
    with wave.open(str(audio_path), "rb") as clip:
        duration = clip.getnframes() / 16000
        pcm = clip.readframes(clip.getnframes())
    if duration < 0.1:  # nothing to hear
        return {"language": None, "text": "", "segments": []}
    with _speech_lock:
        result = _ask_worker({"model": str(_gguf(model_id)), "wav": str(audio_path), "terms": terms, "threads": speech_threads()})
    if result.get("cut"):
        print(f"[ASR] {result['cut']} in one clip, kept the text before it", flush=True)
    words = [(a, b, w) for a, b, w in result["words"]]
    segments = lines_from_words(words) if words else [
        {"start": 0.0, "end": duration, "text": result["text"].strip()}] if result["text"].strip() else []
    if segments:
        segments[0]["start"] = _speech_start(pcm, segments[0]["start"])
    return {"language": result["language"], "text": result["text"], "segments": segments}


def _speech_start(pcm: bytes, word_at: float) -> float:
    """Where the speech that holds a clip's first word begins: streaming models time that
    word late, and a clip can open with a silence or a chime long before it."""
    import numpy as np
    sound = np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768
    steps = len(sound) // 1600   # 0.1 s
    if not steps:
        return 0.0
    level = 20 * np.log10(np.sqrt((sound[:steps * 1600].reshape(steps, 1600) ** 2).mean(axis=1)) + 1e-7)
    loud = level > max(-55.0, float(level.max()) - 35)
    at = min(steps - 1, int(word_at * 10))
    start, quiet = None, 0
    for i in range(at, -1, -1):
        if loud[i]:
            start, quiet = i, 0
        else:
            quiet += 1
            if start is not None and quiet >= SENTENCE_PAUSE_S * 10 or start is None and quiet > 15:
                break
    return word_at if start is None else min(word_at, start / 10)


def lines_from_words(words: list[tuple[float, float, str]]) -> list[dict[str, Any]]:
    """Timed words as transcript lines: a new one after a pause, at a sentence
    end once the line is a few words long, or when it gets too long."""
    lines: list[list[tuple[float, float, str]]] = []
    for word in words:
        line = lines[-1] if lines else None
        if line is None or word[0] - line[-1][1] >= SENTENCE_PAUSE_S or word[1] - line[0][0] > LINE_MAX_S \
                or (len(line) >= 4 and line[-1][2][-1] in ".?!।"):
            lines.append([word])
        else:
            line.append(word)
    return [{"start": line[0][0], "end": max(line[-1][1], line[0][0] + 0.05), "text": " ".join(w[2] for w in line)}
            for line in lines]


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
            release_speech()  # transcription is over; both together crowd a 16 GB Mac
            file = _gguf(self.model_id)
            import power
            cores = 2 if power.strain() else threads()
            with ai_trace.span("model_load", "model.load", provider=self.trace_provider, model=self.model_id):
                self._model = Llama(model_path=str(file), n_ctx=self.CONTEXT, n_threads=cores,
                                    n_threads_batch=cores, n_gpu_layers=0, verbose=False)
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
