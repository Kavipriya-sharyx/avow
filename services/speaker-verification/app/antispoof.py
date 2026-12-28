"""Spoof detection: the pretrained AASIST model (CPU), used exactly as published.

The score is the model's probability that the speech is real ("bonafide"), from 0 to 1. It was trained
on ASVspoof 2019 logical access: AI voices (text-to-speech and voice conversion), not replayed audio.
The threshold is not calibrated on our audio.

Audio stays in memory. Nothing here logs.
"""

from __future__ import annotations

import os
import threading
from typing import Protocol

import numpy as np

MODEL_COMMIT = "a04c9863f63d44471dde8a6abcb3b082b07cd1d1"
MODEL_NAME = f"AASIST (clovaai/aasist@{MODEL_COMMIT[:7]})"
WEIGHTS_FILE = "AASIST.pth"
WEIGHTS_SHA256 = "51d2d9cf0738172f61e2a384ec50a54a55363240f67c971ed55a92435bc1a1c0"
INPUT_SAMPLES = 64_600  # about 4.04 s at 16 kHz
BONAFIDE = 1            # the model's output index for real speech (data_utils.py: "bonafide" -> 1)

# config/AASIST.conf, "model_config"
MODEL_CONFIG = {
    "nb_samp": INPUT_SAMPLES,
    "first_conv": 128,
    "filts": [70, [1, 32], [32, 32], [32, 64], [64, 64]],
    "gat_dims": [64, 32],
    "pool_ratios": [0.5, 0.7, 0.5, 0.5],
    "temperatures": [2.0, 2.0, 100.0, 100.0],
}


class Detector(Protocol):
    def score(self, wav: np.ndarray) -> float:
        """16 kHz mono float32 -> probability (0 to 1) that this is real speech."""


def windows(wav: np.ndarray, size: int = INPUT_SAMPLES) -> list:
    """Pieces of exactly `size` samples that together cover the whole recording.

    A short recording is repeated until it fills one piece, as the model's own code does. A long one is
    cut into consecutive pieces, with a last piece that ends where the recording ends. (The published
    evaluation reads only the first piece, which would miss audio spliced in later.)
    """
    if len(wav) == 0:
        raise ValueError("no audio")
    if len(wav) <= size:
        return [np.tile(wav, size // len(wav) + 1)[:size]]
    parts = [wav[i : i + size] for i in range(0, len(wav) - size + 1, size)]
    if len(wav) % size:
        parts.append(wav[-size:])
    return parts


class AasistDetector:
    """Loads the weights from a local folder. It never downloads anything."""

    def __init__(self, model_dir: str):
        import torch  # noqa: PLC0415

        from .aasist_model import Model  # noqa: PLC0415

        self._torch = torch
        self._model = Model(MODEL_CONFIG)
        state = torch.load(os.path.join(model_dir, WEIGHTS_FILE), map_location="cpu", weights_only=True)
        self._model.load_state_dict(state)
        self._model.eval()
        self._lock = threading.Lock()

    def score(self, wav: np.ndarray) -> float:
        """The lowest score of any piece: one spoofed part is enough to matter."""
        scores = []
        with self._lock, self._torch.inference_mode():
            for part in windows(wav):
                tensor = self._torch.from_numpy(np.array(part, dtype=np.float32)).unsqueeze(0)
                _, output = self._model(tensor)
                scores.append(float(self._torch.softmax(output, dim=1)[0, BONAFIDE]))
        return float(np.min(scores))  # np.min keeps a NaN, so a broken result is never hidden


def is_spoof(score: float, threshold: float) -> bool:
    """Below the threshold is flagged; at the threshold passes. A score that is not a probability is an error."""
    if not 0.0 <= score <= 1.0:  # also true for NaN
        raise ValueError("the anti-spoof score is not a probability")
    return score < threshold
