"""Settings, all from environment variables."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from typing import Mapping, Optional


@dataclass(frozen=True)
class Settings:
    token_sha256: str = ""
    threshold: float = 0.25
    min_speech_seconds: float = 3.0
    max_audio_seconds: float = 1200.0
    max_file_mb: int = 60
    max_request_mb: int = 300
    max_batch_files: int = 100
    model_dir: str = "/opt/model"
    tmp_dir: Optional[str] = None  # None: the system temp folder
    allow_mono_whole_file: bool = False
    enable_diarization: bool = False
    hf_token: str = ""

    @classmethod
    def from_env(cls, env: Mapping[str, str] = os.environ) -> "Settings":
        def flag(name: str) -> bool:
            return env.get(name, "").strip().lower() in ("1", "true", "yes", "on")

        def number(name: str, default, cast):
            raw = env.get(name, "").strip()
            return cast(raw) if raw else default

        token = env.get("API_TOKEN_SHA256", "").strip().lower()
        if token and not re.fullmatch(r"[0-9a-f]{64}", token):
            token = ""  # same as the registry: a malformed hash switches the protected API off
        return cls(
            token_sha256=token,
            threshold=number("SAME_SPEAKER_THRESHOLD", cls.threshold, float),
            min_speech_seconds=number("MIN_SPEECH_SECONDS", cls.min_speech_seconds, float),
            max_audio_seconds=number("MAX_AUDIO_SECONDS", cls.max_audio_seconds, float),
            max_file_mb=number("MAX_FILE_MB", cls.max_file_mb, int),
            max_request_mb=number("MAX_REQUEST_MB", cls.max_request_mb, int),
            max_batch_files=number("MAX_BATCH_FILES", cls.max_batch_files, int),
            model_dir=env.get("MODEL_DIR", "").strip() or cls.model_dir,
            tmp_dir=env.get("UPLOAD_TMP_DIR", "").strip() or None,
            allow_mono_whole_file=flag("ALLOW_MONO_WHOLE_FILE"),
            enable_diarization=flag("ENABLE_DIARIZATION"),
            hf_token=env.get("HF_TOKEN", "").strip(),
        )
