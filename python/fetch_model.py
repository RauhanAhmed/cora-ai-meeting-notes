#!/usr/bin/env python3
"""Download the default speech model, so the first recording and live captions
need not wait for it. Run by scripts/install.sh and scripts/bootstrap.sh; does
nothing when the model is already there. Only public model files are fetched."""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path


def main() -> int:
    os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
    # The app makes its own data folder when it first opens; importing its code must not.
    os.environ["VOICECOACH_DATA_DIR"] = tempfile.mkdtemp(prefix="cora-model-")
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from pipeline import config, local_engine
    model = local_engine.SPEECH_DEFAULT
    if config.model_ready(model):
        print("  already on this Mac")
        return 0
    try:
        from huggingface_hub import snapshot_download
        snapshot_download(repo_id=model, allow_patterns=local_engine.download_patterns(model))
    except Exception as exc:  # noqa: BLE001 - the installer only needs to know it did not work
        print(f"  {type(exc).__name__}: {str(exc)[:200]}", file=sys.stderr)
        return 1
    return 0 if config.model_ready(model) else 1


if __name__ == "__main__":
    raise SystemExit(main())
