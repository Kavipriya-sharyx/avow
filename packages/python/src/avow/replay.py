"""Replay and duplicate-intent memory (§5.1, §7) (mirrors replay.ts)."""
from __future__ import annotations

import threading
from typing import Dict, Optional, Tuple

try:
    from typing import Protocol
except ImportError:  # pragma: no cover
    Protocol = object  # type: ignore


class ReplayStore(Protocol):
    """Storage for replay and duplicate detection. Back it with Redis
    (``SET key value NX EXAT exp``) or a database unique index in production."""

    def put_if_absent(self, key: str, value: str, exp: float, now: float) -> Optional[str]:
        """Atomically stores ``key = value`` until ``exp`` (Unix seconds). When the key is
        already stored and not expired, returns the stored value and changes nothing;
        otherwise stores it and returns None."""
        ...


class MemoryReplayStore:
    """In-memory ReplayStore for one process: remembers envelope jti and intent iss+ref until exp."""

    def __init__(self) -> None:
        self._entries: Dict[str, Tuple[str, float]] = {}
        self._last_sweep = 0.0
        self._lock = threading.Lock()

    def _sweep(self, now: float) -> None:
        if now - self._last_sweep < 60 and len(self._entries) < 10_000:
            return
        self._last_sweep = now
        for k in [k for k, (_, exp) in self._entries.items() if exp <= now]:
            del self._entries[k]

    def put_if_absent(self, key: str, value: str, exp: float, now: float) -> Optional[str]:
        with self._lock:
            self._sweep(now)
            existing = self._entries.get(key)
            if existing is not None and existing[1] > now:
                return existing[0]
            self._entries[key] = (value, exp)
            return None

    def size(self) -> int:
        return len(self._entries)


def memory_replay_store() -> MemoryReplayStore:
    return MemoryReplayStore()


def envelope_key(iss: str, jti: str) -> str:
    return f"avow:env:{iss}:{jti}"


def intent_key(iss: str, ref: str) -> str:
    return f"avow:intent:{iss}:{ref}"
