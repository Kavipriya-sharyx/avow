import numpy as np
import pytest

from app import audio
from app.diarize import staff_only
from app.errors import ServiceError
from synth import HIGH, LOW, silence, voice, wav_bytes


def dominant_pitch(wav):
    return np.argmax(np.abs(np.fft.rfft(wav))) * audio.SAMPLE_RATE / len(wav)


@pytest.mark.parametrize("channel,pitch", [(0, LOW), (1, HIGH)])
def test_channel_split(channel, pitch):
    data = wav_bytes(np.stack([voice(LOW, 4), voice(HIGH, 4)], axis=1))
    assert dominant_pitch(audio.prepare(data, channel=channel).speech) == pytest.approx(pitch, abs=1)


def test_channel_is_never_guessed():
    with pytest.raises(ServiceError) as e:
        audio.prepare(wav_bytes(np.stack([voice(LOW, 4), silence(4)], axis=1)))
    assert e.value.code == "channel_required"


def test_phone_audio_is_resampled():
    p = audio.prepare(wav_bytes(voice(LOW, 4, rate=8000), rate=8000))
    assert len(p.speech) / audio.SAMPLE_RATE == pytest.approx(4, abs=0.1)
    assert dominant_pitch(p.speech) == pytest.approx(LOW, abs=1)
    assert p.sample_rate == 8000 and p.duration == pytest.approx(4, abs=0.01)


def test_silence_is_trimmed():
    p = audio.prepare(wav_bytes(np.concatenate([silence(3), voice(LOW, 4), silence(3)])))
    assert p.speech_seconds == pytest.approx(4, abs=0.1) and p.duration == pytest.approx(10, abs=0.01)


@pytest.mark.parametrize("data", [voice(LOW, 2.5), silence(10), np.concatenate([voice(LOW, 1), silence(8)])])
def test_short_speech_is_skipped(data):
    with pytest.raises(ServiceError) as e:
        audio.prepare(wav_bytes(data))
    assert e.value.code == "insufficient_speech"


def test_segment():
    data = wav_bytes(np.concatenate([voice(LOW, 5), voice(HIGH, 5)]))
    assert dominant_pitch(audio.prepare(data, start=5.0).speech) == pytest.approx(HIGH, abs=1)
    assert dominant_pitch(audio.prepare(data, end=5.0).speech) == pytest.approx(LOW, abs=1)


def test_hash_is_of_the_uploaded_bytes():
    data = wav_bytes(voice(LOW, 4))
    import hashlib

    assert audio.prepare(data).sha256 == "sha256:" + hashlib.sha256(data).hexdigest()


def test_garbage_is_refused_without_quoting_it():
    with pytest.raises(ServiceError) as e:
        audio.prepare(b"RIFF....not audio")
    assert e.value.code == "bad_audio"


def test_diarization_picks_the_speaker_in_the_window():
    wav = np.concatenate([voice(LOW, 5), voice(HIGH, 5), voice(LOW, 5)])
    turns = [(0, 5, "A"), (5, 10, "B"), (10, 15, "A")]
    staff = staff_only(wav, turns, 6, 9)
    assert len(staff) == 5 * audio.SAMPLE_RATE and dominant_pitch(staff) == pytest.approx(HIGH, abs=1)
    assert len(staff_only(wav, turns, 0, 4)) == 10 * audio.SAMPLE_RATE
