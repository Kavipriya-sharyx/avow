"""Byte, base64url and JSON helpers that behave like the TypeScript SDK (encoding.ts).

JSON is written the way ECMAScript ``JSON.stringify`` writes it (no whitespace,
ECMAScript number formatting, non-ASCII characters left as they are), so that
objects signed here are byte-for-byte what the TypeScript SDK would sign.
"""
from __future__ import annotations

import base64
import binascii
import json
import math
import os
import re
import time
import uuid as _uuid
from typing import Any, Union

_SURROGATE = re.compile("[\ud800-\udfff]")
_B64URL = re.compile(r"[A-Za-z0-9_-]*")


def utf8(text: str) -> bytes:
    """UTF-8 bytes of a string; lone surrogates become U+FFFD as TextEncoder does."""
    return _SURROGATE.sub("�", text).encode("utf-8")


def to_bytes(data: Union[str, bytes, bytearray, memoryview]) -> bytes:
    if isinstance(data, str):
        return utf8(data)
    if isinstance(data, (bytes, bytearray, memoryview)):
        return bytes(data)
    raise TypeError("expected str or bytes")


def from_utf8(data: bytes) -> str:
    """Strict UTF-8 decode (TextDecoder fatal: true; a leading BOM is dropped)."""
    text = data.decode("utf-8")
    if text.startswith("﻿"):
        text = text[1:]
    return text


def base64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(bytes(data)).decode("ascii").rstrip("=")


def from_base64url(text: str) -> bytes:
    if not isinstance(text, str) or not _B64URL.fullmatch(text):
        raise ValueError("not base64url")
    if len(text) % 4 == 1:
        raise ValueError("not base64url")
    padded = text + "=" * ((4 - len(text) % 4) % 4)
    try:
        return base64.urlsafe_b64decode(padded)
    except (binascii.Error, ValueError) as e:
        raise ValueError("not base64url") from e


def random_id(nbytes: int = 16) -> str:
    return base64url(os.urandom(nbytes))


def uuid() -> str:
    return str(_uuid.uuid4())


def now_seconds() -> int:
    return int(time.time())


# ---------------------------------------------------------------- JSON


def _reject_constant(name: str) -> Any:
    raise ValueError(f"{name} is not JSON")


def parse_json(text: str) -> Any:
    """``JSON.parse``: like ``json.loads`` but rejects NaN and Infinity."""
    return json.loads(text, parse_constant=_reject_constant)


def is_number(v: Any) -> bool:
    """``typeof v === 'number'`` (booleans are not numbers)."""
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def is_integer(v: Any) -> bool:
    """``Number.isInteger(v)``."""
    if isinstance(v, bool):
        return False
    if isinstance(v, int):
        return True
    return isinstance(v, float) and math.isfinite(v) and v.is_integer()


def js_number(value: Union[int, float]) -> str:
    """ECMAScript Number::toString for a finite number (what JSON.stringify writes)."""
    if isinstance(value, int) and abs(value) < 2**53:
        return str(value)
    x = float(value)
    if not math.isfinite(x):
        raise ValueError(f"{value!r} is not a finite number")
    if x == 0:
        return "0"
    sign = "-" if x < 0 else ""
    r = repr(abs(x))  # shortest round-trip digits, like ECMAScript
    if "e" in r:
        mant, exp_s = r.split("e")
        exp = int(exp_s)
    else:
        mant, exp = r, 0
    if "." in mant:
        int_part, frac = mant.split(".")
    else:
        int_part, frac = mant, ""
    if frac == "0":
        frac = ""
    digits = (int_part + frac).lstrip("0")
    # position of the decimal point relative to the start of `digits`
    n = len(int_part.lstrip("0")) + exp if int_part.strip("0") else exp - (len(frac) - len(frac.lstrip("0")))
    digits = digits.rstrip("0") or "0"
    k = len(digits)
    if k <= n <= 21:
        out = digits + "0" * (n - k)
    elif 0 < n <= 21:
        out = digits[:n] + "." + digits[n:]
    elif -6 < n <= 0:
        out = "0." + "0" * (-n) + digits
    else:
        e = n - 1
        es = ("+" if e >= 0 else "-") + str(abs(e))
        out = digits[0] + ("." + digits[1:] if k > 1 else "") + "e" + es
    return sign + out


_ESCAPES = {'"': '\\"', "\\": "\\\\", "\b": "\\b", "\f": "\\f", "\n": "\\n", "\r": "\\r", "\t": "\\t"}
_NEEDS_ESCAPE = re.compile('["\\\\\x00-\x1f\ud800-\udfff]')


def js_string(s: str) -> str:
    """``JSON.stringify`` of a string (well-formed: lone surrogates are escaped)."""

    def repl(m: "re.Match[str]") -> str:
        c = m.group(0)
        if c in _ESCAPES:
            return _ESCAPES[c]
        return "\\u%04x" % ord(c)

    return '"' + _NEEDS_ESCAPE.sub(repl, s) + '"'


def utf16_key(s: str) -> bytes:
    """Sort key that orders strings by UTF-16 code units, as Array.prototype.sort does."""
    return s.encode("utf-16-be", "surrogatepass")


def js_json(value: Any, sort_keys: bool = False, _canonical: bool = False) -> str:
    """Serializes like ``JSON.stringify`` (or RFC 8785 when ``sort_keys``/``_canonical``)."""
    if value is None:
        return "null"
    if value is True:
        return "true"
    if value is False:
        return "false"
    if isinstance(value, (int, float)):
        if isinstance(value, float) and not math.isfinite(value):
            raise TypeError(f"canonical JSON cannot represent {value!r}")
        return js_number(value)
    if isinstance(value, str):
        if _canonical and _SURROGATE.search(value):
            raise TypeError("canonical JSON cannot represent a string with a lone surrogate")
        return js_string(value)
    if isinstance(value, (list, tuple)):
        return "[" + ",".join(js_json(v, sort_keys, _canonical) for v in value) + "]"
    if isinstance(value, dict):
        for k in value:
            if not isinstance(k, str):
                raise TypeError(f"JSON object keys must be strings (got {k!r})")
        keys = sorted(value, key=utf16_key) if sort_keys else list(value)
        return "{" + ",".join(
            js_json(k, sort_keys, _canonical) + ":" + js_json(value[k], sort_keys, _canonical) for k in keys
        ) + "}"
    raise TypeError(f"JSON cannot represent a {type(value).__name__}")
