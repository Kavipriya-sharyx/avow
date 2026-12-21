"""Verifying Avow objects in the order of §3.3 (mirrors verify.ts)."""
from __future__ import annotations

from typing import Any, Dict, Optional

from cryptography.exceptions import InvalidSignature

from .constants import MAX_IAT_SKEW_SECONDS, SUPPORTED_VERSIONS, TYP
from .decode import decode, is_avow_typ, split_jws
from .encoding import from_base64url, from_utf8, is_number, js_json, now_seconds, parse_json
from .errors import AvowError, to_avow_error
from .keys import import_public_key
from .types import KeyResolver, RevocationChecker
from .validate import validate_payload


def _show(v: Any) -> str:
    try:
        return js_json(v)
    except Exception:
        return repr(v)


def _describe(typ: str) -> str:
    return {
        TYP["card"]: "card",
        TYP["intent"]: "intent",
        TYP["grant"]: "grant",
        TYP["envelope"]: "envelope",
        TYP["receipt"]: "receipt",
    }.get(typ, "object")


def verify(
    jws: str,
    resolve_key: KeyResolver,
    now: Optional[float] = None,
    expect_typ: Optional[str] = None,
    is_revoked: Optional[RevocationChecker] = None,
) -> Dict[str, Any]:
    """Verifies an Avow object in the order of §3.3: header (alg, typ), key resolution
    by ``kid``, signature, then v / iat / exp / payload shape / revocation.

    Returns ``{"header", "payload"}``. Raises an AvowError with a stable ``code`` on failure.
    """
    if not callable(resolve_key):
        raise AvowError("unknown_key", "verify() needs resolve_key to find the signer's public key")
    header = decode(jws)["header"]
    if now is None:
        now = now_seconds()

    # 1. Header
    if header.get("alg") != "EdDSA":
        raise AvowError("bad_alg", f'alg must be "EdDSA" (got {_show(header.get("alg"))})')
    typ = header.get("typ")
    if not is_avow_typ(typ):
        raise AvowError("bad_typ", f"typ {_show(typ)} is not an Avow object type")
    if expect_typ and typ != expect_typ:
        raise AvowError("bad_typ", f"expected a {expect_typ} but got a {typ}")
    kid = header.get("kid")
    if not isinstance(kid, str) or not kid:
        raise AvowError("missing_kid", 'the JWS header has no "kid"')
    iss = header.get("iss")
    if not isinstance(iss, str) or not iss:
        raise AvowError("iss_mismatch", 'the JWS header has no "iss"')

    # 2. Key
    try:
        jwk = resolve_key(iss, kid)
    except Exception as err:
        raise to_avow_error(err, "key_fetch_failed") from None
    if not jwk:
        raise AvowError("unknown_key", f'no public key "{kid}" found for {iss}')

    # 3. Signature
    try:
        key = import_public_key(jwk)
        parts = split_jws(jws)
        if "crit" in header:
            raise ValueError('unsupported "crit" header parameter')
        signature = from_base64url(parts[2])
        payload_bytes = from_base64url(parts[1])
    except AvowError:
        raise
    except Exception as err:
        raise AvowError("malformed", f"could not verify JWS: {err}") from None
    try:
        key.verify(signature, (parts[0] + "." + parts[1]).encode("ascii"))
    except (InvalidSignature, ValueError):
        raise AvowError("bad_signature", f'signature does not verify with key "{kid}" of {iss}') from None

    try:
        payload = parse_json(from_utf8(payload_bytes))
    except Exception:
        raise AvowError("malformed", "the JWS payload is not JSON") from None

    # 4. Claims
    if payload.get("iss") != iss:
        raise AvowError("iss_mismatch", f"header iss ({iss}) and payload iss ({payload.get('iss')}) differ")
    v = payload.get("v")
    if not (isinstance(v, str) and v in SUPPORTED_VERSIONS):
        raise AvowError(
            "bad_version",
            f"v must be one of {', '.join(js_json(x) for x in SUPPORTED_VERSIONS)} (got {_show(v)})",
        )
    iat = payload.get("iat")
    if is_number(iat) and iat > now + MAX_IAT_SKEW_SECONDS:
        raise AvowError("iat_in_future", f"iat is {iat - now}s in the future (max {MAX_IAT_SKEW_SECONDS}s)")
    exp = payload.get("exp")
    if is_number(exp) and now >= exp:
        raise AvowError("expired", f"{_describe(typ)} expired {now - exp}s ago")
    validate_payload(typ, payload)
    if is_revoked is not None and is_revoked(iss, payload.get("jti")):
        raise AvowError("revoked", f"{_describe(typ)} {payload.get('jti')} has been revoked by {iss}")
    return {"header": header, "payload": payload}


def try_verify(
    jws: str,
    resolve_key: KeyResolver,
    now: Optional[float] = None,
    expect_typ: Optional[str] = None,
    is_revoked: Optional[RevocationChecker] = None,
) -> Dict[str, Any]:
    """Like verify(), but returns ``{"ok": True, "header", "payload"}`` or ``{"ok": False, "code", "reason"}``."""
    try:
        result = verify(jws, resolve_key, now=now, expect_typ=expect_typ, is_revoked=is_revoked)
        return {"ok": True, **result}
    except Exception as err:
        e = to_avow_error(err)
        return {"ok": False, "code": e.code, "reason": e.message}
