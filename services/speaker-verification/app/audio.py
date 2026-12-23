"""Audio preprocessing: pick the staff speaker's audio, 16 kHz mono, silence removed.

Everything works on bytes in memory. Nothing here opens a file, writes to disk, or logs anything
about the audio itself.
"""

from __future__ import annotations

import hashlib
import io
from dataclasses import dataclass, field
from math import gcd
from typing import Optional, Tuple

import numpy as np
import soundfile as sf
from scipy.signal import resample_poly

from .errors import ServiceError

SAMPLE_RATE = 16_000
FRAME = int(0.030 * SAMPLE_RATE)


@dataclass(frozen=True)
class Prepared:
    """The speech to embed, plus the non-sensitive facts about the recording."""

    speech: np.ndarray
    sha256: str          # of the uploaded bytes, for later disputes: the audio itself is not kept
    duration: float      # seconds in the file
    sample_rate: int     # of the file
    speech_seconds: float
    window: np.ndarray = field(default=None, repr=False)  # the same channel and time window, silence kept


def read_audio(data: bytes, max_seconds: float) -> Tuple[np.ndarray, int]:
    """Returns (samples x channels, sample_rate). The length is checked before decoding."""
    try:
        info = sf.info(io.BytesIO(data))
        if info.duration > max_seconds:
            raise ServiceError(413, "audio_too_long", f"audio is longer than {max_seconds:.0f} seconds")
        samples, rate = sf.read(io.BytesIO(data), dtype="float32", always_2d=True)
    except ServiceError:
        raise
    except Exception:
        raise ServiceError(422, "bad_audio", "could not decode the file (use WAV, FLAC, OGG or MP3)") from None
    if samples.shape[0] == 0:
        raise ServiceError(422, "bad_audio", "the file has no audio")
    return samples, rate


def select_channel(samples: np.ndarray, channel: Optional[int]) -> np.ndarray:
    """A file with several channels needs an explicit channel number. It is never guessed."""
    channels = samples.shape[1]
    if channels == 1:
        if channel not in (None, 0):
            raise ServiceError(422, "bad_channel", f"the file is mono but channel {channel} was asked for")
        return samples[:, 0]
    if channel is None:
        raise ServiceError(422, "channel_required", f"the file has {channels} channels: say which one is the staff member (staff_channel, 0 = left)")
    if not 0 <= channel < channels:
        raise ServiceError(422, "bad_channel", f"channel must be between 0 and {channels - 1}")
    return samples[:, channel]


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


def prepare(
    data: bytes,
    *,
    channel: Optional[int] = None,
    start: Optional[float] = None,
    end: Optional[float] = None,
    min_speech_seconds: float = 3.0,
    max_seconds: float = 1200.0,
) -> Prepared:
    """Uploaded bytes -> the chosen speaker's speech as 16 kHz mono float32."""
    samples, rate = read_audio(data, max_seconds)
    wav = resample(select_channel(samples, channel), rate)
    window = cut_segment(wav, start, end)
    speech = require_speech(trim_silence(window), min_speech_seconds)
    return Prepared(speech, "sha256:" + hashlib.sha256(data).hexdigest(), samples.shape[0] / rate, rate, len(speech) / SAMPLE_RATE, window)
