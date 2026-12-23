"""Speech to text with a local faster-whisper model (CPU).

The model is never told which digits are expected: no prompt, no hotwords, no prefix. It loads from
a local folder and gets the samples as an array, so nothing is downloaded or written.
"""

from __future__ import annotations

import logging
import threading
from typing import Optional, Protocol

import numpy as np

MIN_AVG_LOGPROB = -1.0
MAX_NO_SPEECH_PROB = 0.6
MAX_COMPRESSION_RATIO = 2.4


class Transcriber(Protocol):
    def transcribe(self, wav: np.ndarray) -> Optional[str]:
        """16 kHz mono float32 -> what was said, or None when the speech is unclear."""


def clear_text(segments) -> Optional[str]:
    """The joined text, or None if there is none or the model is unsure of any part of it."""
    parts = []
    for s in segments:
        if s.avg_logprob < MIN_AVG_LOGPROB or s.no_speech_prob > MAX_NO_SPEECH_PROB or s.compression_ratio > MAX_COMPRESSION_RATIO:
            return None
        parts.append(s.text)
    return " ".join(parts).strip() or None


class WhisperTranscriber:
    def __init__(self, model_dir: str, threads: int = 2):
        from faster_whisper import WhisperModel  # noqa: PLC0415

        logging.getLogger("faster_whisper").disabled = True  # its debug messages could quote speech
        self._model = WhisperModel(model_dir, device="cpu", compute_type="int8", cpu_threads=threads, local_files_only=True)
        self._lock = threading.Lock()

    def transcribe(self, wav: np.ndarray) -> Optional[str]:
        with self._lock:
            segments, _info = self._model.transcribe(
                np.ascontiguousarray(wav, dtype=np.float32),
                task="transcribe",
                beam_size=5,
                temperature=0.0,  # one pass: no retries with random sampling
                condition_on_previous_text=False,
            )
            return clear_text(segments)  # the generator does the work, so read it inside the lock
