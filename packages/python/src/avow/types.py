"""Shared types: the Signer and result records."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Mapping, Optional, Union

Jwk = Dict[str, Any]
#: Finds the public key for a signer's Avow ID and key ID, or None when unknown.
KeyResolver = Callable[[str, str], Optional[Jwk]]
#: Revocation hook (§11): return True when the issuer has revoked this jti.
RevocationChecker = Callable[[str, str], bool]


@dataclass
class Signer:
    """A signing identity: a private Ed25519 JWK, its key ID and the signer's Avow ID."""

    private_jwk: Jwk
    kid: str
    iss: str


SignerLike = Union[Signer, Mapping[str, Any]]


def signer_fields(signer: Any) -> Optional[Dict[str, Any]]:
    """Normalizes a Signer dataclass or mapping (``private_jwk`` or ``privateJwk``)."""
    if isinstance(signer, Signer):
        return {"private_jwk": signer.private_jwk, "kid": signer.kid, "iss": signer.iss}
    if isinstance(signer, Mapping):
        jwk = signer.get("private_jwk", signer.get("privateJwk"))
        return {"private_jwk": jwk, "kid": signer.get("kid"), "iss": signer.get("iss")}
    if signer is not None and hasattr(signer, "private_jwk"):
        return {"private_jwk": signer.private_jwk, "kid": getattr(signer, "kid", None), "iss": getattr(signer, "iss", None)}
    return None


@dataclass
class GrantChainResult:
    ok: bool
    code: Optional[str] = None
    reason: Optional[str] = None
    #: The leaf grant with limits and confirmations inherited down the chain and the earliest exp.
    effective: Optional[Dict[str, Any]] = None
    #: Verified grant payloads, leaf first.
    grants: Optional[List[Dict[str, Any]]] = None


@dataclass
class ReceiptChainResult:
    ok: bool
    #: Index of the first receipt that is invalid or does not follow its predecessor.
    broken_at: Optional[int] = None
    code: Optional[str] = None
    reason: Optional[str] = None
    #: Hash of the last receipt: the log head (§8).
    head: Optional[str] = None


@dataclass
class CheckToolResult:
    ok: bool
    code: Optional[str] = None
    reason: Optional[str] = None
    #: The card entry that matched.
    entry: Optional[Dict[str, Any]] = None


@dataclass
class CheckActionResult:
    ok: bool
    status: int
    code: Optional[str] = None
    reason: Optional[str] = None
    card: Optional[Dict[str, Any]] = None
    intent: Optional[Dict[str, Any]] = None
    envelope: Optional[Dict[str, Any]] = None
    #: The effective (leaf) grant, with limits inherited down the chain.
    grant: Optional[Dict[str, Any]] = None
    #: True when the action is listed in the grant's ``confirm``: get an explicit yes and record it in the receipt (§6.2).
    needs_confirmation: Optional[bool] = None
