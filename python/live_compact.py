#!/usr/bin/env python3
"""On-device multilingual live captions: a streaming compact speech model
(pipeline/local_engine.py) on either chip, about 30 languages including Hindi.

dual-capture runs one of these per track with the contract of
capture/LiveEngine.swift: 16 kHz mono Float32 LE on stdin until EOF (or --wav),
LIVE_* lines on stdout.

    python live_compact.py --track mic|sys --model <id-or-path> [--wav FILE [--realtime]]

The voice detector, segments, late-audio handling and output are live_whisper's;
the difference is that this model streams: each chunk is decoded once as it
arrives, instead of the whole segment again and again. Nothing leaves this Mac
and nothing is downloaded: a missing model is LIVE_ERROR model_missing.
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from typing import Callable

sys.path.insert(0, str(Path(__file__).resolve().parent))

import live_whisper  # noqa: E402

ENGINE = "transcribe_cpp"
THREADS = 2       # per track; a call must keep the other cores
FEED_S = 0.5      # audio handed to the model at a time


class StreamLive(live_whisper.WhisperLive):
    """`recognize` opens a stream (feed, committed, finish, close), one per
    segment of speech."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.stream, self.fed = None, 0

    def _push(self) -> None:
        if self.stream is None:
            self.stream, self.fed = self.recognize(), 0
        if self.fed < len(self.open):
            self.stream.feed(self.np.concatenate(self.open[self.fed:]).astype(self.np.float32))
            self.fed = len(self.open)

    def feed(self, chunk, arrived=None, decode=True) -> None:
        super().feed(chunk, arrived, decode=False)  # partials are ours
        if decode and self.open and (len(self.open) - self.fed) * live_whisper.CHUNK >= FEED_S * live_whisper.SAMPLE_RATE:
            self._push()
            words = readable(self.stream.committed()).split()
            # The last committed word may still be growing.
            if len(words) - 1 > len(self.stabilizer.stable):
                self.stabilizer.stable = words[:-1]
                end = self._now_s()
                self.emit("LIVE_PARTIAL", {"track": self.track, "seg": self.seg, "start": round(self.open_start, 3),
                                           "end": round(end, 3), "text": " ".join(words[:-1]), "lag_ms": self._lag_ms(end)})

    def _decode(self) -> str:
        self._push()
        return readable(self.stream.finish())

    def close(self) -> None:
        super().close()
        if self.stream is not None:
            self.stream.close()
        self.stream, self.fed = None, 0


def readable(text: str) -> str:
    from pipeline.romanize import target_script, transliterate
    return live_whisper.tidy(transliterate(text) if target_script() == "roman" else text)


def stream_opener(model_id: str) -> Callable:
    os.environ["HF_HUB_OFFLINE"] = "1"
    from pipeline import config, local_engine
    if not Path(model_id).is_file() and not config.model_ready(model_id):
        raise FileNotFoundError(model_id)
    import transcribe_cpp
    transcribe_cpp.set_log_callback(lambda *_: None)
    model = transcribe_cpp.Model(str(local_engine._gguf(model_id)))
    session = model.session(n_threads=THREADS)

    class Stream:
        """One segment's stream; the session is reused for the next one."""
        def __init__(self):
            self._context = session.stream()
            self._stream = self._context.__enter__()
            self.feed = self._stream.feed

        def committed(self) -> str:
            return self._stream.text().committed

        def finish(self) -> str:
            self._stream.finalize()
            return self._stream.text().full

        def close(self) -> None:
            self._context.__exit__(None, None, None)
    return Stream


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--track", choices=("mic", "sys"), required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--wav", help="read this file instead of stdin (test seam)")
    parser.add_argument("--realtime", action="store_true", help="pace --wav at real time")
    args = parser.parse_args()
    chunks = live_whisper._wav_chunks(args.wav) if args.wav else live_whisper._stdin_chunks(sys.stdin.buffer)
    return live_whisper.run(args.track, chunks, lambda: stream_opener(args.model), args.model,
                            realtime=args.realtime, live=StreamLive, engine_name=ENGINE)


if __name__ == "__main__":
    raise SystemExit(main())
