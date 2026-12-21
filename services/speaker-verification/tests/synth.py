"""Synthetic "voices" (harmonics of a base pitch) and a fake model. No real voices are used."""

from __future__ import annotations

import io

import numpy as np
import soundfile as sf

LOW, HIGH = 110.0, 290.0  # two clearly different "speakers"


def voice(pitch: float, seconds: float, rate: int = 16_000, seed: int = 0) -> np.ndarray:
    t = np.arange(int(seconds * rate)) / rate
    wave = sum(np.sin(2 * np.pi * pitch * k * t) / k for k in range(1, 6))
    noise = np.random.default_rng(seed).normal(0, 0.01, len(t))
    return (0.2 * wave + noise).astype(np.float32)


def silence(seconds: float, rate: int = 16_000) -> np.ndarray:
    return np.zeros(int(seconds * rate), dtype=np.float32)


def wav_bytes(data: np.ndarray, rate: int = 16_000) -> bytes:
    buffer = io.BytesIO()
    sf.write(buffer, data, rate, format="WAV", subtype="PCM_16")
    return buffer.getvalue()


class FakeEmbedder:
    """192 numbers from the spectrum: the same pitch gives nearly the same vector."""

    def embed(self, wav: np.ndarray) -> np.ndarray:
        frames = wav[: len(wav) // 4096 * 4096].reshape(-1, 4096)
        spectrum = np.abs(np.fft.rfft(frames * np.hanning(4096), axis=1)).mean(axis=0)
        bands = spectrum[:768].reshape(192, 4).sum(axis=1)  # up to 3 kHz
        return (bands / np.linalg.norm(bands)).astype(np.float32)
