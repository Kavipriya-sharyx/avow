"""The ECAPA-TDNN speaker model (CPU)."""

from __future__ import annotations

import tempfile
import threading
from typing import Protocol

import numpy as np

from .audio import SAMPLE_RATE

EMBEDDING_DIM = 192
WINDOW = 30 * SAMPLE_RATE  # long audio is embedded in windows to keep memory flat


class Embedder(Protocol):
    def embed(self, wav: np.ndarray) -> np.ndarray:
        """16 kHz mono float32 -> unit-length embedding of EMBEDDING_DIM numbers."""


def normalise(v: np.ndarray) -> np.ndarray:
    n = float(np.linalg.norm(v))
    return v / n if n > 0 else v


def cosine(a: np.ndarray, b: np.ndarray) -> float:
    return float(np.clip(np.dot(normalise(a), normalise(b)), -1.0, 1.0))


def windows(wav: np.ndarray, size: int = WINDOW) -> list:
    """Splits into windows; a short last piece is joined to the one before it."""
    parts = [wav[i : i + size] for i in range(0, len(wav), size)]
    if len(parts) > 1 and len(parts[-1]) < size // 3:
        tail = parts.pop()
        parts[-1] = np.concatenate([parts[-1], tail])
    return parts


class SpeechBrainEmbedder:
    """Loads the model from a local folder. It never downloads anything."""

    def __init__(self, model_dir: str):
        import torch  # noqa: PLC0415
        from speechbrain.inference.speaker import EncoderClassifier  # noqa: PLC0415

        self._torch = torch
        self._links = tempfile.TemporaryDirectory(prefix="sb-")  # SpeechBrain wants a writable savedir
        self._model = EncoderClassifier.from_hparams(
            source=model_dir,
            savedir=self._links.name,
            overrides={"pretrained_path": model_dir},
            run_opts={"device": "cpu"},
        )
        self._lock = threading.Lock()

    def embed(self, wav: np.ndarray) -> np.ndarray:
        parts = windows(wav)
        total = np.zeros(EMBEDDING_DIM, dtype=np.float64)
        with self._lock, self._torch.inference_mode():
            for part in parts:
                tensor = self._torch.from_numpy(np.ascontiguousarray(part, dtype=np.float32)).unsqueeze(0)
                vec = self._model.encode_batch(tensor).squeeze().cpu().numpy().astype(np.float64)
                total += normalise(vec) * len(part)
        return normalise(total).astype(np.float32)
