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
import re
import sys
import wave

NICE = 10
# Little words that tell English written in Hindi letters ("लेट अस रिव्यू द प्लान") from Hindi.
_ENGLISH = set("द एंड एन्ड ऑफ फॉर टू इज अस वी विद दिस दैट आर वॉज बिफोर ऑन इट यू कैन विल प्लीज आवर बिकॉज".split())
_HINDI = set("है हैं हूं हूँ हो का की के को में से और पर ने था थी थे नहीं यह ये वह हम मैं आप कर रहा रही रहे भी गा गी गे लेकिन कि मुझे हमें मेरा मेरी मेरे लिए चाहिए क्या अभी करना करो करते करेंगे अपना अपने उसको इसको".split())


def english_in_hindi_letters(text: str) -> bool:
    """Nemotron can mistake Indian-accented English for Hindi and spell it out in Hindi letters."""
    words = re.findall(r"[\u0900-\u0963]+", text)
    return sum(w in _ENGLISH for w in words) >= 2 and not any(w in _HINDI for w in words)


def main() -> int:
    try:
        os.nice(NICE)
    except OSError:
        pass  # already as low as macOS allows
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
                if english_in_hindi_letters(result.text) and "en-US" in model.capabilities.languages:
                    try:
                        english = session.run(pcm, language="en-US", **vocabulary)
                    except (transcribe_cpp.OutputTruncated, transcribe_cpp.OutputRepetition):
                        english = result  # the first try was whole: keep it
                    if not re.search(r"[\u0900-\u097f]", english.text):
                        result = english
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
