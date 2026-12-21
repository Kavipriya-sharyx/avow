"""Ed25519 JWK handling (mirrors keys.ts)."""
from __future__ import annotations

import hashlib
from typing import Any, Dict, Optional, Union

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat, PublicFormat

from .encoding import base64url, from_base64url, js_string, utf8
from .errors import AvowError

Jwk = Dict[str, Any]


def generate_key_pair() -> Dict[str, Any]:
    """Generates an Ed25519 key pair. ``kid`` is the RFC 7638 JWK thumbprint (§3.2)."""
    sk = Ed25519PrivateKey.generate()
    d = sk.private_bytes(Encoding.Raw, PrivateFormat.Raw, NoEncryption())
    x = sk.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    public = {"kty": "OKP", "crv": "Ed25519", "x": base64url(x)}
    kid = thumbprint(public)
    return {
        "private_jwk": {"crv": "Ed25519", "d": base64url(d), "x": base64url(x), "kty": "OKP", "kid": kid, "alg": "EdDSA", "use": "sig"},
        "public_jwk": {**public, "kid": kid, "alg": "EdDSA", "use": "sig"},
        "kid": kid,
    }


def public_jwk_of(jwk: Jwk) -> Jwk:
    """Strips the private part of an Ed25519 JWK."""
    out: Jwk = {"kty": jwk.get("kty"), "crv": jwk.get("crv"), "x": jwk.get("x")}
    for k in ("kid", "alg", "use"):
        if k in jwk:
            out[k] = jwk[k]
    return out


def thumbprint(jwk: Jwk) -> str:
    """RFC 7638 SHA-256 thumbprint, base64url."""
    for k in ("crv", "kty", "x"):
        if not isinstance(jwk.get(k), str):
            raise ValueError(f'JWK "{k}" must be a string')
    data = '{"crv":%s,"kty":%s,"x":%s}' % tuple(js_string(jwk[k]) for k in ("crv", "kty", "x"))
    return base64url(hashlib.sha256(utf8(data)).digest())


def is_ed25519(jwk: Any) -> bool:
    return isinstance(jwk, dict) and jwk.get("kty") == "OKP" and jwk.get("crv") == "Ed25519" and isinstance(jwk.get("x"), str)


def find_key(jwk_set: Any, kid: str) -> Optional[Jwk]:
    """Finds a key by ``kid`` in a JWK set; keys without a ``kid`` match on their thumbprint."""
    if isinstance(jwk_set, (list, tuple)):
        keys = jwk_set
    elif isinstance(jwk_set, dict) and isinstance(jwk_set.get("keys"), list):
        keys = jwk_set["keys"]
    else:
        return None
    for key in keys:
        if not is_ed25519(key):
            continue
        key_id = key["kid"] if isinstance(key.get("kid"), str) else thumbprint(key)
        if key_id == kid:
            return public_jwk_of(key)
    return None


def _check(jwk: Any) -> None:
    if not is_ed25519(jwk):
        raise AvowError("unknown_key", 'key must be an Ed25519 JWK ({"kty": "OKP", "crv": "Ed25519", "x": ...})')


def import_public_key(jwk: Jwk) -> Ed25519PublicKey:
    _check(jwk)
    x = from_base64url(jwk["x"])
    if len(x) != 32:
        raise ValueError("invalid Ed25519 public key length")
    return Ed25519PublicKey.from_public_bytes(x)


def import_private_key(jwk: Jwk) -> Ed25519PrivateKey:
    _check(jwk)
    if not isinstance(jwk.get("d"), str):
        raise AvowError("invalid_payload", 'the private JWK has no "d"')
    d = from_base64url(jwk["d"])
    if len(d) != 32:
        raise ValueError("invalid Ed25519 private key length")
    sk = Ed25519PrivateKey.from_private_bytes(d)
    x = sk.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    if base64url(x) != jwk["x"]:
        raise ValueError('the private JWK "d" does not match its "x"')
    return sk
