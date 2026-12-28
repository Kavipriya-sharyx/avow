"""Who is speaking, among a few enrolled people: FAKE, a speaker's name, NOT_MATCHED or RETRY.

The spoof check comes first and is final: a recording it flags is FAKE, and no voice is scored or
even decrypted for it. A name is returned only if that voice reaches the threshold, never just for
being the closest. A model that fails gives RETRY, never a name.

Honest limit: the spoof model was not trained on replayed audio and misses many AI clones.
"""

from __future__ import annotations

import logging
from typing import Callable, Dict, Sequence

import numpy as np

from . import antispoof
from .model import cosine, normalise

FAKE, NOT_MATCHED, RETRY = "FAKE", "NOT_MATCHED", "RETRY"
RESERVED = (FAKE, NOT_MATCHED, RETRY)
RETRY_AUDIO = ("insufficient_speech", "bad_audio")  # silent, too short or unreadable

log = logging.getLogger("speaker")


def average(vectors: Sequence[np.ndarray]) -> np.ndarray:
    """One voiceprint from several clips: each clip counts equally."""
    return normalise(np.mean([normalise(v) for v in vectors], axis=0)).astype(np.float32)


def decide(prepared, *, detector, embedder, voiceprints: Callable[[], Dict[str, np.ndarray]],
           spoof_threshold: float, speaker_threshold: float) -> str:
    try:
        if antispoof.is_spoof(detector.score(prepared.window), spoof_threshold):
            return FAKE
    except Exception as e:  # only the type: the message could quote the audio
        log.error("spoof detection failed: %s", type(e).__name__)
        return RETRY
    stored = voiceprints()  # a key or database failure is the caller's 503, not a result
    try:
        fresh = embedder.embed(prepared.speech)
        scores = {name: cosine(vector, fresh) for name, vector in stored.items()}
        if not all(np.isfinite(s) for s in scores.values()):
            raise ValueError("a score is not a number")
    except Exception as e:
        log.error("speaker model failed: %s", type(e).__name__)
        return RETRY
    name = max(scores, key=scores.get, default=None)
    return name.upper() if name is not None and scores[name] >= speaker_threshold else NOT_MATCHED
