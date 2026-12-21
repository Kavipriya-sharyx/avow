"""Audio preprocessing: pick the staff speaker's audio, 16 kHz mono, silence removed.

Nothing here writes to disk or logs anything about the audio itself.
"""

from __future__ import annotations

from math import gcd
from pathlib import Path
from typing import Optional, Tuple, Union

import numpy as np
import soundfile as sf
from scipy.signal import resample_poly

from .errors import ServiceError

SAMPLE_RATE = 16_000
FRAME = int(0.030 * SAMPLE_RATE)


def read_audio(path: Union[str, Path], max_seconds: float) -> Tuple[np.ndarray, int]:
    """Returns (samples x channels, sample_rate). The length is checked before decoding."""
    try:
        info = sf.info(str(path))
        if info.duration > max_seconds:
            raise ServiceError(413, "audio_too_long", f"audio is longer than {max_seconds:.0f} seconds")
        data, rate = sf.read(str(path), dtype="float32", always_2d=True)
    except ServiceError:
        raise
    except Exception:
        # The library's message can contain the file path, so it is not passed on.
        raise ServiceError(422, "bad_audio", "could not decode the file (use WAV, FLAC, OGG or MP3)") from None
    if data.shape[0] == 0:
        raise ServiceError(422, "bad_audio", "the file has no audio")
    return data, rate


def select_channel(data: np.ndarray, channel: Optional[int]) -> np.ndarray:
    """A file with several channels needs an explicit channel number. It is never guessed."""
    channels = data.shape[1]
    if channels == 1:
        if channel not in (None, 0):
            raise ServiceError(422, "bad_channel", f"the file is mono but channel {channel} was asked for")
        return data[:, 0]
    if channel is None:
        raise ServiceError(422, "channel_required", f"the file has {channels} channels: say which one is the staff member (staff_channel, 0 = left)")
    if not 0 <= channel < channels:
        raise ServiceError(422, "bad_channel", f"channel must be between 0 and {channels - 1}")
    return data[:, channel]


def resample(wav: np.ndarray, rate: int) -> np.ndarray:
    if rate == SAMPLE_RATE:
        return wav.astype(np.float32)
    g = gcd(rate, SAMPLE_RATE)
    return resample_poly(wav, SAMPLE_RATE // g, rate // g).astype(np.float32)


def cut_segment(wav: np.ndarray, start: Optional[float], end: Optional[float]) -> np.ndarray:
    """Keeps start..end seconds of a 16 kHz signal. Either end may be left open."""
    if start is None and end is None:
        return wav
    a = 0 if start is None else int(round(start * SAMPLE_RATE))
    b = len(wav) if end is None else min(int(round(end * SAMPLE_RATE)), len(wav))
    if a < 0 or b <= a:
        raise ServiceError(422, "bad_segment", "staff_start / staff_end do not describe a part of the file")
    return wav[a:b]


def trim_silence(wav: np.ndarray) -> np.ndarray:
    """Energy-based: drops 30 ms frames that are very quiet compared with the loud parts.

    It removes silence, not noise: steady loud noise or music counts as speech.
    """
    n = len(wav) // FRAME
    if n == 0:
        return wav[:0]
    frames = wav[: n * FRAME].reshape(n, FRAME)
    rms = np.sqrt(np.mean(np.square(frames, dtype=np.float64), axis=1))
    db = 20 * np.log10(rms + 1e-10)
    floor = max(np.percentile(db, 95) - 35.0, -55.0)
    return frames[db > floor].reshape(-1)


def require_speech(wav: np.ndarray, min_seconds: float) -> np.ndarray:
    seconds = len(wav) / SAMPLE_RATE
    if seconds < min_seconds:
        raise ServiceError(422, "insufficient_speech", f"{seconds:.1f} s of speech, at least {min_seconds:g} s is needed")
    return wav


def load_speech(
    path: Union[str, Path],
    *,
    channel: Optional[int] = None,
    start: Optional[float] = None,
    end: Optional[float] = None,
    min_speech_seconds: float = 3.0,
    max_seconds: float = 1200.0,
) -> np.ndarray:
    """File -> the chosen speaker's speech as 16 kHz mono float32."""
    data, rate = read_audio(path, max_seconds)
    wav = resample(select_channel(data, channel), rate)
    return require_speech(trim_silence(cut_segment(wav, start, end)), min_speech_seconds)
