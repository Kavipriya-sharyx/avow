"""HTTP binding (§9.1): Avow-* headers and a framework-neutral request check (mirrors http.ts)."""
from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional, Sequence, Union

from .check import check_action, intent_issuer
from .resolvers import CardResolver, well_known_card_resolver
from .types import CheckActionResult, KeyResolver, RevocationChecker

HEADER = {
    "envelope": "Avow-Envelope",
    "intent": "Avow-Intent",
    "grant": "Avow-Grant",
    "receipt": "Avow-Receipt",
}


def avow_headers(envelope: str, intent: Optional[str] = None, grants: Optional[Sequence[str]] = None) -> Dict[str, str]:
    """Builds the HTTP headers of §9.1. Grants are listed leaf first, separated by commas."""
    out = {HEADER["envelope"]: envelope}
    if intent:
        out[HEADER["intent"]] = intent
    if grants:
        out[HEADER["grant"]] = ",".join(grants)
    return out


def _get_header(headers: Any, name: str) -> Optional[str]:
    lower = name.lower()
    items = getattr(headers, "items", None)
    if callable(items):
        for key, value in items():
            if not isinstance(key, str) or key.lower() != lower or value is None:
                continue
            if isinstance(value, (list, tuple)):
                return ",".join(value)
            return value
        return None
    get = getattr(headers, "get", None)
    if callable(get):
        return get(name)
    return None


def read_avow_headers(headers: Any) -> Dict[str, Any]:
    """Reads Avow-Envelope, Avow-Intent and Avow-Grant (comma-separated chain) from request
    headers: a dict (case-insensitive lookup), any mapping, or an object with ``get``."""
    envelope = (_get_header(headers, HEADER["envelope"]) or "").strip()
    intent = (_get_header(headers, HEADER["intent"]) or "").strip()
    grants = [g.strip() for g in (_get_header(headers, HEADER["grant"]) or "").split(",") if g.strip()]
    out: Dict[str, Any] = {}
    if envelope:
        out["envelope"] = envelope
    if intent:
        out["intent"] = intent
    out["grants"] = grants
    return out


def verify_http_request(
    headers: Any,
    resolve_key: KeyResolver,
    body: Union[str, bytes, None] = b"",
    card: Optional[str] = None,
    resolve_card: Optional[CardResolver] = None,
    now: Optional[float] = None,
    seen: Any = None,
    audience: Union[Dict[str, Any], str, None] = None,
    country: Optional[str] = None,
    amount: Optional[Dict[str, Any]] = None,
    is_revoked: Optional[RevocationChecker] = None,
) -> CheckActionResult:
    """Framework-neutral check of an incoming HTTP request (§9.1). Pass the raw body
    bytes exactly as received. Respond with ``result.status`` when not ok."""
    h = read_avow_headers(headers)
    envelope, intent, grants = h.get("envelope"), h.get("intent"), h["grants"]
    missing: List[str] = [
        n for n, absent in ((HEADER["envelope"], not envelope), (HEADER["intent"], not intent), (HEADER["grant"], not grants)) if absent
    ]
    if missing:
        return CheckActionResult(
            ok=False, status=401, code="missing_header",
            reason=f"missing header{'s' if len(missing) > 1 else ''}: {', '.join(missing)}",
        )
    card_jws = card
    if not card_jws:
        agent_id = intent_issuer(intent)
        if not agent_id:
            return CheckActionResult(ok=False, status=401, code="malformed", reason="Avow-Intent is not a readable JWS")
        try:
            card_jws = (resolve_card or well_known_card_resolver())(agent_id)
        except Exception as err:
            return CheckActionResult(ok=False, status=401, code="key_fetch_failed", reason=str(err))
        if not card_jws:
            return CheckActionResult(ok=False, status=401, code="unknown_key", reason=f"no Agent Card found for {agent_id}")
    return check_action(
        envelope=envelope, intent=intent, grants=grants, card=card_jws, resolve_key=resolve_key, body=body,
        now=now, seen=seen, audience=audience, country=country, amount=amount, is_revoked=is_revoked,
    )
