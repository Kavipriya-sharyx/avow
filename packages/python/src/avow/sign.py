"""Signing Avow objects as compact JWS (mirrors sign.ts)."""
from __future__ import annotations

from typing import Any, Dict, Optional, Union

from .constants import DEFAULT_ENVELOPE_TTL_SECONDS, DEFAULT_INTENT_TTL_SECONDS, TYP, VERSION
from .decode import decode
from .encoding import base64url, is_integer, js_json, now_seconds, random_id, utf8, uuid
from .errors import AvowError
from .hash import hash, hash_ref
from .ids import is_avow_id
from .keys import import_private_key
from .types import SignerLike, signer_fields
from .validate import validate_payload

Payload = Dict[str, Any]


def _check_signer(signer: SignerLike) -> Dict[str, Any]:
    s = signer_fields(signer)
    if s is None:
        raise AvowError("invalid_payload", "signer is required: {private_jwk, kid, iss}")
    if not is_avow_id(s["iss"]):
        raise AvowError("invalid_payload", f"signer.iss must be the signer's Avow ID (got {s['iss']!r})")
    if not isinstance(s["kid"], str) or not s["kid"]:
        raise AvowError("missing_kid", "signer.kid is required")
    jwk = s["private_jwk"]
    if not isinstance(jwk, dict) or not isinstance(jwk.get("d"), str):
        raise AvowError("invalid_payload", 'signer.private_jwk must be a private Ed25519 JWK (it has no "d")')
    return s


def _iss_of(signer: SignerLike) -> Any:
    s = signer_fields(signer)
    return s["iss"] if s else None


def _with_defaults(payload: Payload, signer: SignerLike) -> Payload:
    iss = _iss_of(signer)
    if payload.get("iss") is not None and payload.get("iss") != iss:
        raise AvowError("iss_mismatch", f"payload.iss ({payload.get('iss')}) does not match the signer ({iss})")
    rest = {k: v for k, v in payload.items() if k not in ("v", "iat", "jti", "iss")}
    out: Payload = {
        "v": payload["v"] if payload.get("v") is not None else VERSION,
        "iss": iss,
        "iat": payload["iat"] if payload.get("iat") is not None else now_seconds(),
        "jti": payload["jti"] if payload.get("jti") is not None else uuid(),
    }
    out.update(rest)
    return out


def sign_object(typ: str, payload: Payload, signer: SignerLike) -> str:
    """Low-level: validates a complete payload and signs it as a compact JWS with the
    Avow protected header. The create_* helpers fill defaults first."""
    s = _check_signer(signer)
    if not isinstance(payload, dict) or payload.get("iss") != s["iss"]:
        got = payload.get("iss") if isinstance(payload, dict) else None
        raise AvowError("iss_mismatch", f"payload.iss ({got}) does not match the signer ({s['iss']})")
    validate_payload(typ, payload)
    key = import_private_key(s["private_jwk"])
    header = {"alg": "EdDSA", "typ": typ, "kid": s["kid"], "iss": s["iss"]}
    signing_input = base64url(utf8(js_json(header))) + "." + base64url(utf8(js_json(payload)))
    signature = key.sign(signing_input.encode("ascii"))
    return signing_input + "." + base64url(signature)


def create_card(payload: Payload, signer: SignerLike) -> str:
    """Signs an Agent Card (§4). The signer is the operator; ``operator.id`` defaults to the signer."""
    full = _with_defaults(payload, signer)
    if full.get("operator") is None:
        full["operator"] = {"id": _iss_of(signer)}
    return sign_object(TYP["card"], full, signer)


def create_intent(payload: Payload, signer: SignerLike) -> str:
    """Signs an Intent (§5). ``exp`` defaults to one hour; ``grant`` may be a grant JWS or its hash."""
    full = _with_defaults(payload, signer)
    if full.get("exp") is None:
        full["exp"] = full["iat"] + DEFAULT_INTENT_TTL_SECONDS
    if isinstance(full.get("grant"), str):
        full["grant"] = hash_ref(full["grant"])
    return sign_object(TYP["intent"], full, signer)


def create_grant(payload: Payload, signer: SignerLike) -> str:
    """Signs a Grant (§6). ``exp`` is required; ``parent`` may be the parent grant JWS or its hash."""
    full = _with_defaults(payload, signer)
    if isinstance(full.get("parent"), str):
        full["parent"] = hash_ref(full["parent"])
    return sign_object(TYP["grant"], full, signer)


def create_envelope(input: Dict[str, Any], signer: SignerLike) -> str:
    """Signs an Envelope (§7): computes body_hash, nonce, exp and the intent/grant hashes.

    ``input`` keys: ``to``, ``intent`` (JWS or hash), ``grant`` (leaf grant JWS or hash),
    ``action``, and optionally ``body`` (str/bytes, default empty), ``ttl_seconds``
    (default 300; ``ttlSeconds`` is accepted too), ``display``, ``iat``, ``jti``, ``nonce``.
    """
    iat = input["iat"] if input.get("iat") is not None else now_seconds()
    ttl = input.get("ttl_seconds", input.get("ttlSeconds"))
    if ttl is None:
        ttl = DEFAULT_ENVELOPE_TTL_SECONDS
    if not is_integer(ttl) or ttl <= 0:
        raise AvowError("invalid_payload", "ttl_seconds must be a positive integer")
    if not isinstance(input.get("intent"), str) or not isinstance(input.get("grant"), str):
        raise AvowError("invalid_payload", "envelope needs the intent and grant (JWS or hash)")
    body = input.get("body")
    payload: Payload = {
        "v": VERSION,
        "iss": _iss_of(signer),
        "iat": iat,
        "exp": iat + int(ttl),
        "jti": input["jti"] if input.get("jti") is not None else uuid(),
        "to": input.get("to"),
        "intent": hash_ref(input["intent"]),
        "grant": hash_ref(input["grant"]),
        "action": input.get("action"),
        "body_hash": hash(b"" if body is None else body),
        "nonce": input["nonce"] if input.get("nonce") is not None else random_id(16),
    }
    if input.get("display") is not None:
        payload["display"] = input["display"]
    return sign_object(TYP["envelope"], payload, signer)


def create_receipt(payload: Payload, signer: SignerLike, prev: Optional[str] = None) -> str:
    """Signs a Receipt (§8).

    Pass the previous receipt JWS of the same log as ``prev``; seq and prev are
    then set to continue the hash chain. Without ``prev``, the receipt starts a
    new log (seq 1) unless seq/prev are given. ``envelope``, ``intent`` and
    ``grant`` may be JWSs or hashes.
    """
    full = _with_defaults(payload, signer)
    if prev is not None:
        previous = decode(prev)["payload"]
        log = full["log"] if full.get("log") is not None else previous.get("log")
        if previous.get("log") != log:
            raise AvowError("log_mismatch", f"previous receipt is in log {previous.get('log')}, not {log}")
        if not is_integer(previous.get("seq")):
            raise AvowError("invalid_payload", "previous receipt has no seq")
        full["log"] = log
        full["seq"] = int(previous["seq"]) + 1
        full["prev"] = hash(prev)
    else:
        if full.get("log") is None:
            full["log"] = _iss_of(signer)
        if full.get("seq") is None:
            full["seq"] = 1
        if full.get("prev") is None:
            full.pop("prev", None)
    for key in ("envelope", "intent", "grant"):
        if isinstance(full.get(key), str):
            full[key] = hash_ref(full[key])
    return sign_object(TYP["receipt"], full, signer)
