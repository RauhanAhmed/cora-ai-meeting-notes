"""The call track stays in step with the mic when some of its audio never came."""
import os
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
CAPTURE = ROOT / "capture" / "dual-capture"

pytestmark = pytest.mark.skipif(sys.platform != "darwin" or not shutil.which("swiftc") or not shutil.which("ffmpeg"),
                                reason="needs macOS, swiftc and ffmpeg")


def beeps(file, track):
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(file), "-map", f"0:a:{track}", "-ac", "1", "-ar", "8000", "-f", "f32le", "-"],
                         capture_output=True, check=True).stdout
    audio = np.frombuffer(raw, np.float32)
    loud = np.array([abs(audio[i:i + 80]).max() > 0.1 for i in range(0, len(audio), 80)])
    return np.flatnonzero(loud & ~np.r_[False, loud[:-1]]) / 100, len(audio) / 8000


def test_missing_call_audio_becomes_silence(tmp_path):
    subprocess.run(["make", "capture/dual-capture"], cwd=ROOT, check=True, capture_output=True)
    out = tmp_path / "gaps.mov"
    said = subprocess.run([str(CAPTURE), "--gap-test", str(out)], capture_output=True, text=True, timeout=60, check=True).stdout
    mic, mic_length = beeps(out, 0)
    call, call_length = beeps(out, 1)
    assert np.allclose(mic, range(0, 40, 5), atol=0.06)
    assert np.allclose(call, [5, 10, 15, 20, 25, 30, 34.79], atol=0.06), "each beep where it was, whatever was missing or drifted before it"
    assert mic_length == pytest.approx(40, abs=0.1) and call_length == pytest.approx(39.58, abs=0.1)
    assert "Call track: 8.7s without audio kept as silence" in said


@pytest.mark.parametrize("missing, silent, length", [("GAP_TEST_NO_MIC", 0, 36.6), ("GAP_TEST_NO_CALL", 1, 40)])
def test_a_side_with_no_sound_at_all_is_a_silent_track(tmp_path, missing, silent, length):
    """No microphone on this Mac, or no permission for the call's sound: both tracks stay in their place."""
    subprocess.run(["make", "capture/dual-capture"], cwd=ROOT, check=True, capture_output=True)
    out = tmp_path / "one-sided.mov"
    subprocess.run([str(CAPTURE), "--gap-test", str(out)], capture_output=True, timeout=60, check=True, env={**os.environ, missing: "1"})
    heard, _ = beeps(out, silent)
    other, _ = beeps(out, 1 - silent)
    assert len(heard) == 0 and len(other) >= 7
    assert beeps(out, silent)[1] == pytest.approx(length, abs=0.3)
