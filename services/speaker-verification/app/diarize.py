"""Optional pyannote diarization for mono calls. Off by default.

The staff_start / staff_end window is used only to find *which* detected speaker is the staff
member; all of that speaker's speech in the call is then used. Without a window there is no way
to know who is who, so diarization is not attempted.

pyannote.audio is not part of the Docker image (see requirements-diarization.txt).
"""

from __future__ import annotations

from typing import Iterable, Optional, Tuple

import numpy as np

from .audio import SAMPLE_RATE
from .errors import ServiceError

Turn = Tuple[float, float, str]  # start seconds, end seconds, speaker label


def staff_only(wav: np.ndarray, turns: Iterable[Turn], start: Optional[float], end: Optional[float]) -> np.ndarray:
    """Audio of the speaker who talks most inside the window, with overlapping speech removed."""
    turns = list(turns)
    lo, hi = start or 0.0, end if end is not None else len(wav) / SAMPLE_RATE
    talk: dict = {}
    for a, b, who in turns:
        talk[who] = talk.get(who, 0.0) + max(0.0, min(b, hi) - max(a, lo))
    if not talk or max(talk.values()) <= 0:
        raise ServiceError(422, "diarization_failed", "no speaker was found inside staff_start / staff_end")
    staff = max(talk, key=talk.get)
    mask = np.zeros(len(wav), dtype=bool)
    for a, b, who in turns:
        if who == staff:
            mask[int(a * SAMPLE_RATE) : int(b * SAMPLE_RATE)] = True
    for a, b, who in turns:
        if who != staff:
            mask[int(a * SAMPLE_RATE) : int(b * SAMPLE_RATE)] = False
    return wav[mask]


class PyannoteDiarizer:
    def __init__(self, hf_token: str):
        import torch  # noqa: PLC0415 - heavy, only when diarization is switched on
        from pyannote.audio import Pipeline  # noqa: PLC0415

        self._torch = torch
        self._pipeline = Pipeline.from_pretrained("pyannote/speaker-diarization-3.1", use_auth_token=hf_token or None)
        if self._pipeline is None:
            raise RuntimeError("pyannote pipeline not available: check HF_TOKEN and accept the model terms")

    def turns(self, wav: np.ndarray, *, detect_speakers: bool = False) -> list:
        tensor = self._torch.from_numpy(np.ascontiguousarray(wav)).unsqueeze(0)
        options = {"max_speakers": 2} if detect_speakers else {"num_speakers": 2}
        result = self._pipeline({"waveform": tensor, "sample_rate": SAMPLE_RATE}, **options)
        return [(t.start, t.end, who) for t, _, who in result.itertracks(yield_label=True)]
