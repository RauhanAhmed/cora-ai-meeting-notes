"""The call's track starts when its first sound arrives, up to a second after the
mic's. Everything that compares or mixes the two must put that head start back."""
import shutil
import subprocess

import numpy as np
import pytest

import voice_memo_pipeline as vmp
from pipeline import audio

pytestmark = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")


@pytest.fixture
def recording(tmp_path):
    """Mic: a tone at 3-4 s. Call: its track starts at 0.8 s, with a tone at the same 3-4 s."""
    path = tmp_path / "audio.mov"
    tone = "aevalsrc='if(between(t,{a},{b}),0.3*sin(2*PI*{f}*t),0)':s=48000:d={d}"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", tone.format(a=3, b=4, f=440, d=6),
                    "-itsoffset", "0.8", "-f", "lavfi", "-i", tone.format(a=2.2, b=3.2, f=600, d=5.2),
                    "-map", "0:a", "-map", "1:a", "-c:a", "aac", str(path)], check=True)
    return path


def sounding(levels):
    loud = [i for i, db in enumerate(levels) if db > -40]
    return loud[0] / 10, (loud[-1] + 1) / 10


def test_levels_of_both_tracks_share_one_clock(recording):
    for track in (0, 1):
        assert sounding(audio.track_levels(recording, track)) == pytest.approx((3.0, 4.0), abs=0.11)


@pytest.mark.parametrize("mix", ["transcription", "playback", "archive"])
def test_every_mix_puts_the_call_where_it_was(recording, tmp_path, mix):
    out, track = tmp_path / "out.m4a", 0
    if mix == "transcription":
        out = audio.ensure_mixed_audio(recording)
        assert out != recording
    elif mix == "playback":
        assert vmp.build_playback_mix(recording, out)
    else:
        assert vmp.clean_track_audio(recording, out)
        track = 1
    start, end = sounding(audio.track_levels(out, track))
    assert np.allclose((start, end), (3.0, 4.0), atol=0.15)


def test_the_archive_uses_apples_encoder_when_this_ffmpeg_has_it():
    import shutil

    from pipeline import audio
    ffmpeg = shutil.which("ffmpeg")
    listed = subprocess.run([ffmpeg, "-hide_banner", "-encoders"], capture_output=True, text=True).stdout
    assert audio.aac_encoder(ffmpeg) == ("aac_at" if " aac_at " in listed else "aac")
    assert audio.aac_encoder("/nonexistent/ffmpeg") == "aac"
