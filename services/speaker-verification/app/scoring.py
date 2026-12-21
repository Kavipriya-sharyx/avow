"""Pair building and statistics."""

from __future__ import annotations

from itertools import combinations
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np

from .model import cosine


def all_pairs(staff: Dict[str, str], embeddings: Dict[str, np.ndarray]) -> List[dict]:
    """Every pair of calls. staff maps call_id -> staff_id."""
    return [
        {
            "call_a": a,
            "call_b": b,
            "staff_a": staff[a],
            "staff_b": staff[b],
            "same_speaker": staff[a] == staff[b],
            "score": round(cosine(embeddings[a], embeddings[b]), 6),
        }
        for a, b in combinations(sorted(embeddings), 2)
    ]


def summary(scores: Sequence[float]) -> dict:
    if not len(scores):
        return {"count": 0, "mean": None, "min": None, "max": None}
    return {"count": len(scores), "mean": round(float(np.mean(scores)), 6), "min": round(float(min(scores)), 6), "max": round(float(max(scores)), 6)}


def error_rates(same: Sequence[float], diff: Sequence[float], threshold: float) -> Tuple[float, float]:
    """(false accept rate, false reject rate). A pair is accepted when score >= threshold."""
    far = float(np.mean(np.asarray(diff) >= threshold))
    frr = float(np.mean(np.asarray(same) < threshold))
    return far, frr


def equal_error_rate(same: Sequence[float], diff: Sequence[float]) -> Optional[Tuple[float, float]]:
    """(EER, threshold), or None if either group is empty.

    Thresholds tried are the midpoints between neighbouring scores, so with perfectly
    separated groups the threshold lands in the middle of the gap.
    """
    if not len(same) or not len(diff):
        return None
    values = np.unique(np.concatenate([same, diff]))
    candidates = np.concatenate([[values[0] - 1e-6], (values[:-1] + values[1:]) / 2, [values[-1] + 1e-6]])
    rates = [error_rates(same, diff, t) for t in candidates]
    keys = [(round(abs(far - frr), 12), round((far + frr) / 2, 12)) for far, frr in rates]
    best = min(keys)
    ties = [float(t) for t, k in zip(candidates, keys) if k == best]
    return best[1], (ties[0] + ties[-1]) / 2
