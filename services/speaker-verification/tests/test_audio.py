import numpy as np
import pytest
import soundfile as sf

from app import audio
from app.diarize import staff_only
from app.errors import ServiceError
from synth import HIGH, LOW, silence, voice


def write(tmp_path, data, rate=16_000, name="a.wav"):
    path = tmp_path / name
    sf.write(path, data, rate, subtype="PCM_16")
    return path


def dominant_pitch(wav):
    return np.argmax(np.abs(np.fft.rfft(wav))) * audio.SAMPLE_RATE / len(wav)


@pytest.mark.parametrize("channel,pitch", [(0, LOW), (1, HIGH)])
def test_channel_split(tmp_path, channel, pitch):
    path = write(tmp_path, np.stack([voice(LOW, 4), voice(HIGH, 4)], axis=1))
    assert dominant_pitch(audio.load_speech(path, channel=channel)) == pytest.approx(pitch, abs=1)


def test_channel_is_never_guessed(tmp_path):
    path = write(tmp_path, np.stack([voice(LOW, 4), silence(4)], axis=1))
    with pytest.raises(ServiceError) as e:
        audio.load_speech(path)
    assert e.value.code == "channel_required"


def test_phone_audio_is_resampled(tmp_path):
    path = write(tmp_path, voice(LOW, 4, rate=8000), rate=8000)
    wav = audio.load_speech(path)
    assert len(wav) / audio.SAMPLE_RATE == pytest.approx(4, abs=0.1)
    assert dominant_pitch(wav) == pytest.approx(LOW, abs=1)


def test_silence_is_trimmed(tmp_path):
    path = write(tmp_path, np.concatenate([silence(3), voice(LOW, 4), silence(3)]))
    assert len(audio.load_speech(path)) / audio.SAMPLE_RATE == pytest.approx(4, abs=0.1)


@pytest.mark.parametrize("data", [voice(LOW, 2.5), silence(10), np.concatenate([voice(LOW, 1), silence(8)])])
def test_short_speech_is_skipped(tmp_path, data):
    with pytest.raises(ServiceError) as e:
        audio.load_speech(write(tmp_path, data))
    assert e.value.code == "insufficient_speech"


def test_segment(tmp_path):
    path = write(tmp_path, np.concatenate([voice(LOW, 5), voice(HIGH, 5)]))
    assert dominant_pitch(audio.load_speech(path, start=5.0)) == pytest.approx(HIGH, abs=1)
    assert dominant_pitch(audio.load_speech(path, end=5.0)) == pytest.approx(LOW, abs=1)


def test_diarization_picks_the_speaker_in_the_window():
    wav = np.concatenate([voice(LOW, 5), voice(HIGH, 5), voice(LOW, 5)])
    turns = [(0, 5, "A"), (5, 10, "B"), (10, 15, "A")]
    staff = staff_only(wav, turns, 6, 9)
    assert len(staff) == 5 * audio.SAMPLE_RATE and dominant_pitch(staff) == pytest.approx(HIGH, abs=1)
    assert len(staff_only(wav, turns, 0, 4)) == 10 * audio.SAMPLE_RATE
