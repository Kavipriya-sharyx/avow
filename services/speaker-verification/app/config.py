"""Settings, all from environment variables. No secret has a default."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from typing import Mapping

# The model revision the embeddings are made with. Stored with every voiceprint:
# embeddings from another revision cannot be compared, so such a voiceprint must be re-enrolled.
MODEL_REVISION = "0f99f2d0ebe89ac095bcc5903c4dd8f72b367286"


@dataclass(frozen=True)
class Settings:
    # Who may call the API
    customers_file: str = ""          # JSON: per-customer token hash, trusted consent issuers
    admin_token_sha256: str = ""      # SHA-256 of the admin token (customer shredding)
    # Scoring
    threshold: float = 0.25
    min_speech_seconds: float = 3.0
    max_audio_seconds: float = 1200.0
    max_file_mb: int = 60
    max_request_mb: int = 300
    max_batch_files: int = 100
    model_dir: str = "/opt/model"
    model_revision: str = MODEL_REVISION
    allow_mono_whole_file: bool = False
    enable_diarization: bool = False
    hf_token: str = ""
    # Spoken challenge
    challenge_ttl_seconds: int = 60
    challenge_limit: int = 5                 # challenges per customer and speaker ...
    challenge_window_seconds: int = 600      # ... in this many seconds
    challenge_max_audio_seconds: float = 30.0
    asr_model_dir: str = "/opt/asr"
    # Spoof detection. Speech with a "real" probability below this is flagged; 0 flags nothing. 0.5 is the
    # model's own boundary, not fitted to our audio: it also flags many real recordings (see README).
    antispoof_threshold: float = 0.5
    antispoof_model_dir: str = "/opt/antispoof"
    # Consent
    max_consent_days: int = 366
    # Vault Transit (per-customer keys)
    vault_addr: str = ""
    vault_token: str = ""
    vault_role_id: str = ""
    vault_secret_id: str = ""
    vault_shred_token: str = ""      # separate, rarely used credential: only it may delete a customer key
    vault_mount: str = "transit"
    vault_timeout: float = 5.0
    # Encrypted voiceprints
    database_url: str = ""
    # Refuse to start unless the temp folder is RAM-backed (tmpfs). Only tests switch this off.
    require_ram_temp: bool = True

    @classmethod
    def from_env(cls, env: Mapping[str, str] = os.environ) -> "Settings":
        def text(name: str, default: str = "") -> str:
            return env.get(name, "").strip() or default

        def flag(name: str) -> bool:
            return env.get(name, "").strip().lower() in ("1", "true", "yes", "on")

        def number(name: str, default, cast):
            raw = env.get(name, "").strip()
            return cast(raw) if raw else default

        admin = text("ADMIN_TOKEN_SHA256").lower()
        if admin and not re.fullmatch(r"[0-9a-f]{64}", admin):
            admin = ""  # same as the registry: a malformed hash switches that API off
        spoof_threshold = number("ANTISPOOF_THRESHOLD", cls.antispoof_threshold, float)
        if not 0.0 <= spoof_threshold <= 1.0:  # also refuses "nan", which would let everything pass
            raise ValueError("ANTISPOOF_THRESHOLD must be between 0 and 1")
        return cls(
            antispoof_threshold=spoof_threshold,
            antispoof_model_dir=text("ANTISPOOF_MODEL_DIR", cls.antispoof_model_dir),
            customers_file=text("CUSTOMERS_FILE"),
            admin_token_sha256=admin,
            threshold=number("SAME_SPEAKER_THRESHOLD", cls.threshold, float),
            min_speech_seconds=number("MIN_SPEECH_SECONDS", cls.min_speech_seconds, float),
            max_audio_seconds=number("MAX_AUDIO_SECONDS", cls.max_audio_seconds, float),
            max_file_mb=number("MAX_FILE_MB", cls.max_file_mb, int),
            max_request_mb=number("MAX_REQUEST_MB", cls.max_request_mb, int),
            max_batch_files=number("MAX_BATCH_FILES", cls.max_batch_files, int),
            model_dir=text("MODEL_DIR", cls.model_dir),
            allow_mono_whole_file=flag("ALLOW_MONO_WHOLE_FILE"),
            enable_diarization=flag("ENABLE_DIARIZATION"),
            hf_token=text("HF_TOKEN"),
            challenge_ttl_seconds=number("CHALLENGE_TTL_SECONDS", cls.challenge_ttl_seconds, int),
            challenge_limit=number("CHALLENGE_LIMIT", cls.challenge_limit, int),
            challenge_window_seconds=number("CHALLENGE_WINDOW_SECONDS", cls.challenge_window_seconds, int),
            challenge_max_audio_seconds=number("CHALLENGE_MAX_AUDIO_SECONDS", cls.challenge_max_audio_seconds, float),
            asr_model_dir=text("ASR_MODEL_DIR", cls.asr_model_dir),
            max_consent_days=number("MAX_CONSENT_DAYS", cls.max_consent_days, int),
            vault_addr=text("VAULT_ADDR"),
            vault_token=text("VAULT_TOKEN"),
            vault_role_id=text("VAULT_ROLE_ID"),
            vault_secret_id=text("VAULT_SECRET_ID"),
            vault_shred_token=text("VAULT_SHRED_TOKEN"),
            vault_mount=text("VAULT_TRANSIT_MOUNT", cls.vault_mount),
            vault_timeout=number("VAULT_TIMEOUT_SECONDS", cls.vault_timeout, float),
            database_url=text("DATABASE_URL"),
            require_ram_temp=not flag("ALLOW_DISK_TEMP"),
        )
