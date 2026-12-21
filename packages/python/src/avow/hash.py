"""Avow hashes: ``sha256:<base64url>`` (§3.3)."""
from __future__ import annotations

import hashlib
import re
from typing import Any, Union

from .encoding import base64url, to_bytes

HASH_PATTERN = re.compile(r"sha256:[A-Za-z0-9_-]{43}")


def hash(data: Union[str, bytes, bytearray, memoryview]) -> str:
    """Strings are hashed as UTF-8, so the hash of a JWS is the hash of its compact serialization."""
    return "sha256:" + base64url(hashlib.sha256(to_bytes(data)).digest())


def is_hash(value: Any) -> bool:
    return isinstance(value, str) and HASH_PATTERN.fullmatch(value) is not None


def hash_ref(value: str) -> str:
    """Accepts either an Avow hash or a JWS/string, returning the hash."""
    return value if is_hash(value) else hash(value)
