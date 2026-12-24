#!/usr/bin/env python3
"""On-device multilingual live captions: a streaming compact speech model
(pipeline/local_engine.py) on either chip, about 30 languages including Hindi.

dual-capture runs one of these for both tracks (--both-tracks: framed audio on
stdin, so the model is in memory once), or one per track with the contract of
capture/LiveEngine.swift: 16 kHz mono Float32 LE on stdin until EOF (or --wav).
LIVE_* lines on stdout.

    python live_compact.py --track mic|sys --model <id-or-path> [--wav FILE [--realtime]]

The voice detector, segments, late-audio handling and output are live_whisper's;
the difference is that this model streams: each chunk is decoded once as it
arrives, instead of the whole segment again and again. Nothing leaves this Mac
and nothing is downloaded: a missing model is LIVE_ERROR model_missing.
"""
from __future__ import annotations

import argparse
import math
import os
import queue
import sys
import threading
import time
from collections import deque
from pathlib import Path
from typing import Callable

sys.path.insert(0, str(Path(__file__).resolve().parent))

import live_whisper  # noqa: E402

ENGINE = "transcribe_cpp"
THREADS = 2       # per track; a call must keep the other cores
FEED_S = 0.5      # audio handed to the model at a time
SKIP_AFTER_S = 15.0   # this far behind the call, captions jump ahead ...
GIVE_UP_S = 2.0       # ... to about here; at the end, nothing older is still decoded
NICE = 5              # the call and whatever the person is doing come first
HOT = 2               # macOS's heat level (0 none, 1 warm, 2 it slows the Mac down): captions rest from here ...
HEAT_EVERY_S = 10.0   # ... and return once it is below HOT for REST_S
REST_S = 60.0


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

    def drop(self) -> None:
        """Give up the open segment. Words already on screen were said: they stay,
        as a finished line, and the next segment is a new one."""
        if self.open is not None and self.stabilizer.stable:
            end = self._now_s()
            self.emit("LIVE_FINAL", {"track": self.track, "seg": self.seg, "start": round(self.open_start, 3), "end": round(end, 3),
                                     "text": " ".join(self.stabilizer.stable), "lag_ms": self._lag_ms(end)})
            self.seg += 1
            self.last_final_end = max(self.last_final_end, end)
        if self.stream is not None:
            self.stream.close()
        self.stream, self.fed, self.open, self.pre = None, 0, None, []
        self.stabilizer.reset()

    def _decode(self) -> str:
        self._push()
        return readable(self.stream.finish())

    def close(self) -> None:
        super().close()
        if self.stream is not None:
            self.stream.close()
        self.stream, self.fed = None, 0


class Heat:
    """Whether captions should rest because the Mac is hot. The recording goes on,
    and the full transcript is made from it."""
    def __init__(self, level: Callable[[], int], clock: Callable[[], float] = time.monotonic) -> None:
        self.level, self.clock, self.asked, self.hot_at = level, clock, -math.inf, -math.inf

    def resting(self) -> bool:
        now = self.clock()
        if now - self.asked >= HEAT_EVERY_S:
            self.asked = now
            if self.level() >= HOT:
                self.hot_at = now
        return now - self.hot_at < REST_S


def heat_level() -> Callable[[], int]:
    """Reads macOS's own heat level; always 0 where it cannot be read."""
    import ctypes
    try:
        system = ctypes.CDLL("/usr/lib/libSystem.B.dylib")
        token, state = ctypes.c_int(), ctypes.c_uint64()
        if system.notify_register_check(b"com.apple.system.thermalpressurelevel", ctypes.byref(token)) != 0:
            return lambda: 0
        return lambda: state.value if system.notify_get_state(token, ctypes.byref(state)) == 0 else 0
    except (OSError, AttributeError):
        return lambda: 0


class Loudness:
    """Is a stretch of the mic just the call coming out of the loudspeakers? Then
    it is loud only while the call is, and never clearly louder than the echo
    usually is. Asked before decoding, so echo costs nothing. (What slips
    through is still dropped by comparing words: live-transcript.js.)"""
    HOLD = 5         # 0.1 s steps: the room rings on, and the two tracks are not quite in step
    CLEAR_DB = 6.0
    LOUD_DB = -50.0

    def __init__(self) -> None:
        self.call: deque = deque(maxlen=self.HOLD)
        self.gains: deque = deque(maxlen=600)   # mic minus call, dB, while the call plays

    def call_chunk(self, chunk) -> None:
        self.call.append(self._db(chunk))

    def mic_chunk(self, chunk) -> bool:
        """True when this 0.1 s of the mic could be the user."""
        mic, call = self._db(chunk), max(self.call, default=-100.0)
        if call <= self.LOUD_DB:
            return True
        usual = sorted(self.gains)[len(self.gains) // 2] if len(self.gains) >= 20 else None
        self.gains.append(mic - call)
        return usual is None or mic - call >= usual + self.CLEAR_DB

    @staticmethod
    def _db(chunk) -> float:
        return 20 * math.log10(max(live_whisper._rms(chunk), 1e-5))


class MicLive(live_whisper.WhisperLive):
    """Your side: one decode when you finish a phrase, none while you speak (you
    know what you are saying). close() queues the audio; the engine decodes it
    when the other side's stream is not using the model."""

    def __init__(self, *args, loudness: Loudness, **kwargs):
        super().__init__(*args, **kwargs)
        self.loudness, self.mine, self.waiting = loudness, 0, deque()

    def feed(self, chunk, arrived=None, decode=True) -> None:
        was_open = self.open is not None
        yours = self.loudness.mic_chunk(chunk)
        super().feed(chunk, arrived, decode=False)
        if self.open is not None:
            self.mine = (self.mine if was_open else 0) + yours

    def close(self) -> None:
        if self.open is None:
            return
        speech_s = self.speech_chunks * live_whisper.CHUNK / live_whisper.SAMPLE_RATE
        end = round(self._now_s() - self.silence_s, 3)
        if speech_s >= live_whisper.MIN_SPEECH_S and self.mine >= 0.35 * len(self.open):
            self.waiting.append((self._audio(), round(self.open_start, 3), end))
        self.last_final_end = max(self.last_final_end, end)
        self.open, self.pre = None, []

    def drop(self) -> None:
        self.open, self.pre = None, []
        self.waiting.clear()

    def decode_waiting(self) -> None:
        audio, start, end = self.waiting.popleft()
        text = readable(self.recognize(audio)).strip()
        if text:
            self.emit("LIVE_FINAL", {"track": self.track, "seg": self.seg, "start": start, "end": end, "text": text, "lag_ms": self._lag_ms(end)})
            self.seg += 1


def split_frames(stdin):
    """dual-capture's frames for both tracks -> (track, 0.1 s chunk)."""
    import numpy as np
    rest = {"mic": b"", "sys": b""}
    size = live_whisper.CHUNK * 4
    while len(head := stdin.read(8)) == 8:
        track, length = {b"M": "mic", b"S": "sys"}[head[:1]], int.from_bytes(head[4:8], "little")
        rest[track] += stdin.read(length)
        while len(rest[track]) >= size:
            yield track, np.frombuffer(rest[track][:size], dtype=np.float32)
            rest[track] = rest[track][size:]


def run_both(frames, open_model: Callable, model: str, emit: Callable[[str, dict], None] = live_whisper.emit_line,
             heat: Heat | None = None) -> int:
    """Both sides of the call on one loaded model. The other side streams; your
    phrases are decoded in between (the model does one thing at a time)."""
    inbox: "queue.Queue" = queue.Queue()
    ended = threading.Event()

    def reader() -> None:   # starts before the model loads: early speech waits, it is not lost
        for frame in frames:
            inbox.put((*frame, time.monotonic()))
        ended.set()
        inbox.put(None)
    threading.Thread(target=reader, daemon=True).start()
    tracks = ("mic", "sys")
    try:
        open_stream, transcribe = open_model()
    except FileNotFoundError:
        return [emit("LIVE_ERROR", {"track": t, "code": "model_missing"}) for t in tracks] and 3
    except Exception as exc:  # noqa: BLE001
        return [emit("LIVE_ERROR", {"track": t, "code": "model_load_failed_" + type(exc).__name__.lower()[:40]}) for t in tracks] and 3
    for t in tracks:
        emit("LIVE_ENGINE", {"track": t, "engine": ENGINE, "model": model})
    loudness = Loudness()
    call, mic = StreamLive("sys", open_stream, emit), MicLive("mic", transcribe, emit, loudness=loudness)
    skipping = resting = False
    try:
        while (item := inbox.get()) is not None:
            track, chunk, arrived = item
            behind = time.monotonic() - arrived
            if heat is not None and heat.resting() != resting:
                resting = not resting
                if resting:
                    call.drop()
                    mic.drop()
                for t in tracks:
                    emit("LIVE_STATUS", {"track": t, "state": "paused", "code": "hot"} if resting else {"track": t, "state": "running"})
            if resting:
                (call if track == "sys" else mic).samples += len(chunk)
                continue
            if behind > (GIVE_UP_S if skipping else SKIP_AFTER_S) or (ended.is_set() and behind > GIVE_UP_S):
                # A busy Mac: old captions help nobody, and grinding through them makes it
                # busier. Jump to now; the full transcript is made from the recording.
                if not skipping:
                    call.drop()
                    mic.drop()
                skipping = True
                (call if track == "sys" else mic).samples += len(chunk)
                continue
            skipping = False
            if track == "sys":
                loudness.call_chunk(chunk)
                call.feed(chunk, arrived, decode=inbox.qsize() < 4)
            else:
                mic.feed(chunk, arrived)
            if mic.waiting and call.stream is None and inbox.qsize() < 10:
                mic.decode_waiting()
        call.finish()
        mic.finish()
        while mic.waiting:
            mic.decode_waiting()
    except Exception as exc:  # noqa: BLE001
        return [emit("LIVE_ERROR", {"track": t, "code": "decode_failed_" + type(exc).__name__.lower()[:40]}) for t in tracks] and 4
    return 0


def readable(text: str) -> str:
    from pipeline.romanize import target_script, transliterate
    return live_whisper.tidy(transliterate(text) if target_script() == "roman" else text)


def stream_opener(model_id: str) -> Callable:
    return model_calls(model_id)[0]


def model_calls(model_id: str) -> tuple[Callable, Callable]:
    """(open a stream, transcribe one clip), on one loaded model."""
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
    return Stream, lambda audio: session.run(audio).text


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--track", choices=("mic", "sys"))
    parser.add_argument("--both-tracks", action="store_true", help="one process for both; stdin carries dual-capture's frames")
    parser.add_argument("--model", required=True)
    parser.add_argument("--wav", help="read this file instead of stdin (test seam)")
    parser.add_argument("--realtime", action="store_true", help="pace --wav at real time")
    args = parser.parse_args()
    if args.both_tracks:
        try:
            os.nice(NICE)
        except OSError:
            pass  # not allowed: run as before
        return run_both(split_frames(sys.stdin.buffer), lambda: model_calls(args.model), args.model, heat=Heat(heat_level()))
    if not args.track:
        parser.error("--track or --both-tracks is required")
    chunks = live_whisper._wav_chunks(args.wav) if args.wav else live_whisper._stdin_chunks(sys.stdin.buffer)
    return live_whisper.run(args.track, chunks, lambda: stream_opener(args.model), args.model,
                            realtime=args.realtime, live=StreamLive, engine_name=ENGINE)


if __name__ == "__main__":
    raise SystemExit(main())
