#!/usr/bin/env python3
"""The compact speech model, in a process of its own (pipeline/local_engine.py
starts it). It runs at low priority, so a transcription gives way to whatever
the person is doing, and all its memory goes back to macOS when it exits.

One JSON request per line on stdin: {"model": path, "wav": path, "terms": [...],
"threads": n}; one JSON reply per line on stdout: {"language", "text", "words":
[[start, end, word], ...]} or {"error": class name}. Ends with stdin."""
from __future__ import annotations

import json
import os
import sys
import wave

NICE = 10


def main() -> int:
    os.nice(NICE)
    replies = os.fdopen(os.dup(1), "w", buffering=1)
    os.dup2(2, 1)   # whatever a library prints must not land among the replies
    import numpy as np
    import transcribe_cpp
    transcribe_cpp.set_log_callback(lambda *_: None)
    model = session = None
    loaded = opened = None
    for line in sys.stdin:
        try:
            ask = json.loads(line)
            if loaded != ask["model"]:
                if model is not None:
                    model.close()
                model, loaded, opened = transcribe_cpp.Model(ask["model"]), ask["model"], None
            if opened != ask["threads"]:
                session, opened = model.session(n_threads=ask["threads"]), ask["threads"]
            with wave.open(ask["wav"], "rb") as clip:
                pcm = np.frombuffer(clip.readframes(clip.getnframes()), dtype="<i2").astype(np.float32) / 32768
            vocabulary = {"vocabulary": ask["terms"]} if ask.get("terms") and model.supports("vocabulary") else {}
            cut = None
            try:
                result = session.run(pcm, **vocabulary)
            except (transcribe_cpp.OutputTruncated, transcribe_cpp.OutputRepetition) as exc:
                # The decoder looped or ran on: keep what it had, not lose the whole Recording.
                result, cut = exc.partial_result, type(exc).__name__
            reply = {"language": None, "text": "", "words": []} if result is None else {
                "language": result.language or None, "text": result.text,
                "words": [[w.t0_ms / 1000, w.t1_ms / 1000, w.text.strip()] for w in result.words if w.text.strip()]}
            reply["cut"] = cut
        except Exception as exc:  # noqa: BLE001 - the caller raises it; the text could quote a path
            reply = {"error": type(exc).__name__}
        replies.write(json.dumps(reply, ensure_ascii=False) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
