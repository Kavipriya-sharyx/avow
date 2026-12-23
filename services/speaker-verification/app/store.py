"""Where encrypted voiceprints live.

A record holds only: the encrypted embedding, its nonce, the wrapped data key, the customer, the
consent receipt, the audio's SHA-256 and non-sensitive facts about the recording (durations, sample
rate). Never audio, never a plaintext embedding.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, replace
from typing import Dict, List, Optional, Protocol, Tuple

from .errors import ServiceError


@dataclass(frozen=True)
class VoiceprintRecord:
    id: str
    customer_id: str
    speaker_ref: str
    model_revision: str
    ciphertext: bytes
    nonce: bytes
    wrapped_key: str
    vault_key: str
    audio_sha256: str
    audio_seconds: float
    speech_seconds: float
    sample_rate: int
    consent_jti: str
    consent_sha256: str
    consent_jws: str
    created_at: int


@dataclass(frozen=True)
class VerificationRecord:
    customer_id: str
    voiceprint_id: str
    speaker_ref: str
    score: float
    threshold: float
    same_speaker: bool
    audio_sha256: str
    speech_seconds: float
    consent_jti: str
    model_revision: str
    created_at: int


@dataclass(frozen=True)
class ChallengeRecord:
    id: str
    customer_id: str
    speaker_ref: str
    digits: str                       # erased when the challenge is used
    created_at: float
    expires_at: float
    used_at: Optional[float] = None


# Used and expired challenges are kept this long at least, so a late caller still learns why it was refused.
CHALLENGE_KEEP_SECONDS = 3600


def _refusal(used_at: Optional[float], expires_at: float, at: float) -> Optional[ServiceError]:
    if used_at is not None:
        return ServiceError(409, "challenge_used", "this challenge has already been used: ask for a new one")
    if at >= expires_at:
        return ServiceError(410, "challenge_expired", "this challenge has expired: ask for a new one")
    return None


def _not_found() -> ServiceError:
    return ServiceError(404, "challenge_not_found", "no such challenge for this speaker")


def _too_many() -> ServiceError:
    return ServiceError(429, "too_many_challenges", "too many challenges for this speaker: try again later")


class Store(Protocol):
    def add_challenge(self, c: ChallengeRecord, limit: int, window: float) -> None:
        """Stores a challenge, unless the speaker already got `limit` of them in the last `window` seconds (429)."""

    def use_challenge(self, challenge_id: str, customer_id: str, speaker_ref: str, at: float) -> str:
        """Marks the challenge used, atomically, and returns its digits. Each challenge succeeds here once."""

    def put(self, record: VoiceprintRecord) -> None:
        """Adds a voiceprint; enrolling the same speaker again replaces the old one."""

    def get(self, customer_id: str, speaker_ref: str) -> Optional[VoiceprintRecord]: ...

    def add_verification(self, v: VerificationRecord) -> None: ...

    def delete_speaker(self, customer_id: str, speaker_ref: str) -> int: ...

    def delete_customer(self, customer_id: str) -> int: ...

    def verifications(self, customer_id: str, speaker_ref: str) -> List[VerificationRecord]: ...

    def wrapped_keys(self, customer_id: str) -> List[Tuple[str, str]]:
        """(record id, wrapped data key) of every voiceprint of a customer, for key rotation."""

    def set_wrapped_key(self, record_id: str, wrapped_key: str) -> None: ...


class MemoryStore:
    """For tests and runs without a database. Everything is lost when the process ends."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.records: Dict[Tuple[str, str], VoiceprintRecord] = {}
        self.logs: List[VerificationRecord] = []
        self.challenges: Dict[str, ChallengeRecord] = {}

    def add_challenge(self, c: ChallengeRecord, limit: int, window: float) -> None:
        keep = max(window, CHALLENGE_KEEP_SECONDS)
        with self._lock:
            self.challenges = {k: v for k, v in self.challenges.items() if v.created_at > c.created_at - keep}
            recent = sum(v.customer_id == c.customer_id and v.speaker_ref == c.speaker_ref and v.created_at > c.created_at - window
                         for v in self.challenges.values())
            if recent >= limit:
                raise _too_many()
            self.challenges[c.id] = c

    def use_challenge(self, challenge_id: str, customer_id: str, speaker_ref: str, at: float) -> str:
        with self._lock:
            c = self.challenges.get(challenge_id)
            if c is None or (c.customer_id, c.speaker_ref) != (customer_id, speaker_ref):
                raise _not_found()
            refusal = _refusal(c.used_at, c.expires_at, at)
            if refusal:
                raise refusal
            self.challenges[challenge_id] = replace(c, used_at=at, digits="")
            return c.digits

    def put(self, record: VoiceprintRecord) -> None:
        with self._lock:
            self.records[(record.customer_id, record.speaker_ref)] = record

    def get(self, customer_id: str, speaker_ref: str) -> Optional[VoiceprintRecord]:
        return self.records.get((customer_id, speaker_ref))

    def add_verification(self, v: VerificationRecord) -> None:
        with self._lock:
            self.logs.append(v)

    def delete_speaker(self, customer_id: str, speaker_ref: str) -> int:
        with self._lock:
            gone = self.records.pop((customer_id, speaker_ref), None) is not None
            before = len(self.logs)
            self.logs = [x for x in self.logs if not (x.customer_id == customer_id and x.speaker_ref == speaker_ref)]
            self.challenges = {k: v for k, v in self.challenges.items() if (v.customer_id, v.speaker_ref) != (customer_id, speaker_ref)}
            return int(gone) + before - len(self.logs)

    def delete_customer(self, customer_id: str) -> int:
        with self._lock:
            keys = [k for k in self.records if k[0] == customer_id]
            for k in keys:
                del self.records[k]
            before = len(self.logs)
            self.logs = [x for x in self.logs if x.customer_id != customer_id]
            self.challenges = {k: v for k, v in self.challenges.items() if v.customer_id != customer_id}
            return len(keys) + before - len(self.logs)

    def verifications(self, customer_id: str, speaker_ref: str) -> List[VerificationRecord]:
        return [x for x in self.logs if x.customer_id == customer_id and x.speaker_ref == speaker_ref]

    def wrapped_keys(self, customer_id: str) -> List[Tuple[str, str]]:
        return [(r.id, r.wrapped_key) for r in self.records.values() if r.customer_id == customer_id]

    def set_wrapped_key(self, record_id: str, wrapped_key: str) -> None:
        with self._lock:
            for k, r in self.records.items():
                if r.id == record_id:
                    self.records[k] = replace(r, wrapped_key=wrapped_key)


SCHEMA = """
CREATE TABLE IF NOT EXISTS voiceprints (
  id text PRIMARY KEY,
  customer_id text NOT NULL,
  speaker_ref text NOT NULL,
  model_revision text NOT NULL,
  ciphertext bytea NOT NULL,
  nonce bytea NOT NULL,
  wrapped_key text NOT NULL,
  vault_key text NOT NULL,
  audio_sha256 text NOT NULL,
  audio_seconds real NOT NULL,
  speech_seconds real NOT NULL,
  sample_rate integer NOT NULL,
  consent_jti text NOT NULL,
  consent_sha256 text NOT NULL,
  consent_jws text NOT NULL,
  created_at bigint NOT NULL,
  UNIQUE (customer_id, speaker_ref)
);
CREATE TABLE IF NOT EXISTS verifications (
  id bigserial PRIMARY KEY,
  customer_id text NOT NULL,
  voiceprint_id text NOT NULL,
  speaker_ref text NOT NULL,
  score real NOT NULL,
  threshold real NOT NULL,
  same_speaker boolean NOT NULL,
  audio_sha256 text NOT NULL,
  speech_seconds real NOT NULL,
  consent_jti text NOT NULL,
  model_revision text NOT NULL,
  created_at bigint NOT NULL
);
CREATE INDEX IF NOT EXISTS verifications_speaker ON verifications (customer_id, speaker_ref);
CREATE TABLE IF NOT EXISTS challenges (
  id text PRIMARY KEY,
  customer_id text NOT NULL,
  speaker_ref text NOT NULL,
  digits text NOT NULL,
  created_at double precision NOT NULL,
  expires_at double precision NOT NULL,
  used_at double precision
);
CREATE INDEX IF NOT EXISTS challenges_speaker ON challenges (customer_id, speaker_ref, created_at);
"""

_VP_COLUMNS = [
    "id", "customer_id", "speaker_ref", "model_revision", "ciphertext", "nonce", "wrapped_key", "vault_key", "audio_sha256",
    "audio_seconds", "speech_seconds", "sample_rate", "consent_jti", "consent_sha256", "consent_jws", "created_at",
]
_V_COLUMNS = [
    "customer_id", "voiceprint_id", "speaker_ref", "score", "threshold", "same_speaker", "audio_sha256", "speech_seconds",
    "consent_jti", "model_revision", "created_at",
]


class PostgresStore:
    """A separate database owned by this service (not the registry's)."""

    def __init__(self, url: str):
        import psycopg  # noqa: PLC0415

        self._psycopg = psycopg
        self._url = url

    def _run(self, fn):
        try:
            with self._psycopg.connect(self._url, connect_timeout=5) as conn:
                return fn(conn)
        except ServiceError:
            raise
        except Exception:
            raise ServiceError(503, "store_unavailable", "the voiceprint database is not reachable") from None

    def init(self) -> None:
        self._run(lambda c: c.execute(SCHEMA))

    def put(self, r: VoiceprintRecord) -> None:
        cols = ", ".join(_VP_COLUMNS)
        marks = ", ".join(["%s"] * len(_VP_COLUMNS))
        updates = ", ".join(f"{c} = EXCLUDED.{c}" for c in _VP_COLUMNS if c not in ("customer_id", "speaker_ref"))
        values = [getattr(r, c) for c in _VP_COLUMNS]
        self._run(lambda c: c.execute(f"INSERT INTO voiceprints ({cols}) VALUES ({marks}) ON CONFLICT (customer_id, speaker_ref) DO UPDATE SET {updates}", values))

    def get(self, customer_id: str, speaker_ref: str) -> Optional[VoiceprintRecord]:
        row = self._run(lambda c: c.execute(f"SELECT {', '.join(_VP_COLUMNS)} FROM voiceprints WHERE customer_id = %s AND speaker_ref = %s", (customer_id, speaker_ref)).fetchone())
        if not row:
            return None
        values = {c: v for c, v in zip(_VP_COLUMNS, row)}
        values["ciphertext"], values["nonce"] = bytes(values["ciphertext"]), bytes(values["nonce"])
        return VoiceprintRecord(**values)

    def add_verification(self, v: VerificationRecord) -> None:
        marks = ", ".join(["%s"] * len(_V_COLUMNS))
        self._run(lambda c: c.execute(f"INSERT INTO verifications ({', '.join(_V_COLUMNS)}) VALUES ({marks})", [getattr(v, k) for k in _V_COLUMNS]))

    def add_challenge(self, r: ChallengeRecord, limit: int, window: float) -> None:
        def go(c):
            # One at a time per speaker, so parallel requests cannot all slip under the limit.
            c.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (f"{r.customer_id}|{r.speaker_ref}",))
            c.execute("DELETE FROM challenges WHERE created_at <= %s", (r.created_at - max(window, CHALLENGE_KEEP_SECONDS),))
            recent = c.execute("SELECT count(*) FROM challenges WHERE customer_id = %s AND speaker_ref = %s AND created_at > %s",
                               (r.customer_id, r.speaker_ref, r.created_at - window)).fetchone()[0]
            if recent >= limit:
                raise _too_many()
            c.execute("INSERT INTO challenges (id, customer_id, speaker_ref, digits, created_at, expires_at) VALUES (%s, %s, %s, %s, %s, %s)",
                      (r.id, r.customer_id, r.speaker_ref, r.digits, r.created_at, r.expires_at))

        self._run(go)

    def use_challenge(self, challenge_id: str, customer_id: str, speaker_ref: str, at: float) -> str:
        def go(c):
            # FOR UPDATE: a second request waits here, then sees used_at.
            row = c.execute("SELECT digits, used_at, expires_at FROM challenges WHERE id = %s AND customer_id = %s AND speaker_ref = %s FOR UPDATE",
                            (challenge_id, customer_id, speaker_ref)).fetchone()
            if not row:
                raise _not_found()
            refusal = _refusal(row[1], row[2], at)
            if refusal:
                raise refusal
            c.execute("UPDATE challenges SET used_at = %s, digits = '' WHERE id = %s", (at, challenge_id))
            return row[0]

        return self._run(go)

    def delete_speaker(self, customer_id: str, speaker_ref: str) -> int:
        def go(c):
            c.execute("DELETE FROM challenges WHERE customer_id = %s AND speaker_ref = %s", (customer_id, speaker_ref))
            a = c.execute("DELETE FROM voiceprints WHERE customer_id = %s AND speaker_ref = %s", (customer_id, speaker_ref)).rowcount
            b = c.execute("DELETE FROM verifications WHERE customer_id = %s AND speaker_ref = %s", (customer_id, speaker_ref)).rowcount
            return a + b

        return self._run(go)

    def delete_customer(self, customer_id: str) -> int:
        def go(c):
            c.execute("DELETE FROM challenges WHERE customer_id = %s", (customer_id,))
            a = c.execute("DELETE FROM voiceprints WHERE customer_id = %s", (customer_id,)).rowcount
            b = c.execute("DELETE FROM verifications WHERE customer_id = %s", (customer_id,)).rowcount
            return a + b

        return self._run(go)

    def verifications(self, customer_id: str, speaker_ref: str) -> List[VerificationRecord]:
        rows = self._run(lambda c: c.execute(f"SELECT {', '.join(_V_COLUMNS)} FROM verifications WHERE customer_id = %s AND speaker_ref = %s ORDER BY id", (customer_id, speaker_ref)).fetchall())
        return [VerificationRecord(**{c: v for c, v in zip(_V_COLUMNS, row)}) for row in rows]

    def wrapped_keys(self, customer_id: str) -> List[Tuple[str, str]]:
        rows = self._run(lambda c: c.execute("SELECT id, wrapped_key FROM voiceprints WHERE customer_id = %s", (customer_id,)).fetchall())
        return [(r[0], r[1]) for r in rows]

    def set_wrapped_key(self, record_id: str, wrapped_key: str) -> None:
        self._run(lambda c: c.execute("UPDATE voiceprints SET wrapped_key = %s WHERE id = %s", (wrapped_key, record_id)))


def now() -> int:
    return int(time.time())

