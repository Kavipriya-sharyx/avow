"""Decoding a compact JWS without verifying it (mirrors decode.ts)."""
from __future__ import annotations

from typing import Any, Dict

from .constants import ALL_TYPS
from .encoding import from_base64url, from_utf8, parse_json
from .errors import AvowError


def _parse_json_part(part: str, what: str) -> Dict[str, Any]:
    try:
        value = parse_json(from_utf8(from_base64url(part)))
    except Exception:
        raise AvowError("malformed", f"the JWS {what} is not base64url-encoded JSON") from None
    if not isinstance(value, dict):
        raise AvowError("malformed", f"the JWS {what} must be a JSON object")
    return value


def split_jws(jws: Any) -> list:
    if not isinstance(jws, str):
        raise AvowError("malformed", "expected a compact JWS string")
    parts = jws.strip().split(".")
    if len(parts) != 3 or any(len(p) == 0 for p in parts):
        raise AvowError("malformed", 'not a compact JWS: expected three base64url parts separated by "."')
    return parts


def decode(jws: str) -> Dict[str, Any]:
    """Decodes a compact JWS WITHOUT verifying it: ``{"header", "payload"}``. Use ``verify`` before trusting it."""
    parts = split_jws(jws)
    return {"header": _parse_json_part(parts[0], "header"), "payload": _parse_json_part(parts[1], "payload")}


def is_avow_typ(typ: Any) -> bool:
    return isinstance(typ, str) and typ in ALL_TYPS
