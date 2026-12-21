"""Avow IDs: ``avow:<domain>:<kind>:<name>`` (§3.1)."""
from __future__ import annotations

import re
from typing import Any, Dict, Optional

_LABEL = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
_ID_PATTERN = re.compile(
    r"avow:(" + _LABEL + r"(?:\." + _LABEL + r")*):(agent|machine|org|human):([a-z0-9][a-z0-9._-]{0,62})"
)

AVOW_ID_KINDS = ("agent", "machine", "org", "human")


def parse_avow_id(id: Any) -> Optional[Dict[str, str]]:
    """Parses an Avow ID into ``{"domain", "kind", "name"}``; returns None when invalid."""
    if not isinstance(id, str) or len(id) > 400:
        return None
    m = _ID_PATTERN.fullmatch(id)
    if not m:
        return None
    domain = m.group(1)
    if len(domain) > 253:
        return None
    return {"domain": domain, "kind": m.group(2), "name": m.group(3)}


def is_avow_id(id: Any) -> bool:
    return parse_avow_id(id) is not None


def format_avow_id(id: Dict[str, str]) -> str:
    return f"avow:{id['domain']}:{id['kind']}:{id['name']}"
