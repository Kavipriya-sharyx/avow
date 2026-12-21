"""Receiving an action: everything a receiver checks before acting (§7, §9.1) (mirrors check.ts)."""
from __future__ import annotations

from typing import Any, Dict, Optional, Sequence, Union

from .constants import TYP
from .decode import decode
from .encoding import now_seconds
from .errors import to_avow_error
from .grants import verify_grant_chain
from .hash import hash
from .limits import countries_of, same_counterparty, within_hours
from .replay import ReplayStore, envelope_key, intent_key
from .resolvers import card_key_resolver
from .scopes import scope_allowed
from .types import CheckActionResult, KeyResolver, RevocationChecker
from .verify import verify

_UNAUTHENTICATED = frozenset(
    [
        "malformed", "bad_alg", "bad_typ", "missing_kid", "iss_mismatch", "unknown_key", "key_fetch_failed",
        "bad_signature", "bad_version", "iat_in_future", "expired", "missing_exp", "invalid_payload",
        "missing_header", "issuer_mismatch", "intent_mismatch", "grant_mismatch", "body_mismatch",
        "audience_mismatch", "replay", "chain_empty", "chain_broken", "chain_incomplete",
    ]
)


def status_for(code: str) -> int:
    """HTTP status for an error code (§9.1): 401 cannot be trusted, 403 not permitted, 409 duplicate intent."""
    if code == "duplicate_intent":
        return 409
    return 401 if code in _UNAUTHENTICATED else 403


class _Denied(Exception):
    def __init__(self, code: str, reason: str) -> None:
        super().__init__(reason)
        self.code = code
        self.reason = reason


def _deny(code: str, reason: str) -> None:
    raise _Denied(code, reason)


def _verify_as(what: str, jws: str, typ: str, resolve_key: KeyResolver, now: float, is_revoked: Any) -> Dict[str, Any]:
    try:
        return verify(jws, resolve_key, now=now, expect_typ=typ, is_revoked=is_revoked)["payload"]
    except Exception as err:
        e = to_avow_error(err)
        raise _Denied(e.code, f"{what}: {e.message}") from None


def check_action(
    envelope: str,
    intent: str,
    grants: Sequence[str],
    card: str,
    resolve_key: KeyResolver,
    body: Union[str, bytes, None] = b"",
    now: Optional[float] = None,
    seen: Optional[ReplayStore] = None,
    audience: Union[Dict[str, Any], str, None] = None,
    country: Optional[str] = None,
    amount: Optional[Dict[str, Any]] = None,
    is_revoked: Optional[RevocationChecker] = None,
) -> CheckActionResult:
    """Everything a receiver checks before acting on a request (§7, §9.1).

    The card, intent, envelope and grant chain signatures; that they belong
    together (issuers and hashes); the body hash; the scope, purpose, channel,
    hours, countries, counterparties and amount limits; then envelope replay
    and duplicate intent ``ref`` (only with ``seen``). Never raises for invalid input.
    """
    try:
        return _check(envelope, intent, grants, card, resolve_key, body, now, seen, audience, country, amount, is_revoked)
    except _Denied as d:
        return CheckActionResult(ok=False, status=status_for(d.code), code=d.code, reason=d.reason)
    except Exception as err:
        e = to_avow_error(err)
        return CheckActionResult(ok=False, status=status_for(e.code), code=e.code, reason=e.message)


def _check(
    envelope_jws: str,
    intent_jws: str,
    grants: Sequence[str],
    card_jws: str,
    resolve_key0: KeyResolver,
    body: Union[str, bytes, None],
    now: Optional[float],
    seen: Optional[ReplayStore],
    audience: Union[Dict[str, Any], str, None],
    country: Optional[str],
    amount: Optional[Dict[str, Any]],
    is_revoked: Optional[RevocationChecker],
) -> CheckActionResult:
    if now is None:
        now = now_seconds()

    # Identity: the card is signed by the operator; the agent's own keys come from it.
    card = _verify_as("card", card_jws, TYP["card"], resolve_key0, now, is_revoked)
    resolve_key = card_key_resolver(card, resolve_key0)

    intent = _verify_as("intent", intent_jws, TYP["intent"], resolve_key, now, is_revoked)
    envelope = _verify_as("envelope", envelope_jws, TYP["envelope"], resolve_key, now, is_revoked)

    # Binding: one agent, one intent, one body.
    if intent["iss"] != card["sub"]:
        _deny("issuer_mismatch", f"the intent was issued by {intent['iss']}, but the card is for {card['sub']}")
    if envelope["iss"] != intent["iss"]:
        _deny("issuer_mismatch", f"the envelope was issued by {envelope['iss']}, but the intent by {intent['iss']}")
    intent_hash = hash(intent_jws)
    if envelope["intent"] != intent_hash:
        _deny("intent_mismatch", "the envelope does not reference this intent (intent hash differs)")
    if hash(b"" if body is None else body) != envelope["body_hash"]:
        _deny(
            "body_mismatch",
            "the body does not match the envelope body_hash: it was changed in transit, or the wrong body was signed",
        )
    if audience is not None and not _matches_audience(envelope["to"], audience):
        to = envelope["to"]
        _deny("audience_mismatch", f"the envelope is addressed to {to.get('value', to.get('hash'))}, not to this receiver")

    # Permission: the grant chain.
    if not isinstance(grants, (list, tuple)) or len(grants) == 0:
        _deny("chain_empty", "no grant was given")
    leaf_hash = hash(grants[0])
    if envelope["grant"] != leaf_hash:
        _deny("grant_mismatch", "the envelope does not reference this grant (grant hash differs)")
    if "grant" in intent and intent["grant"] != leaf_hash:
        _deny("grant_mismatch", "the intent references a different grant")
    chain = verify_grant_chain(grants, resolve_key, now=now, card=card, is_revoked=is_revoked)
    if not chain.ok:
        _deny(chain.code or "chain_broken", chain.reason or "invalid grant chain")
    grant = chain.effective or {}

    _check_permission(card, intent, envelope, grant, now, country, amount)

    # Replay and duplicates last, so a rejected request does not use up its jti.
    if seen is not None:
        if seen.put_if_absent(envelope_key(envelope["iss"], envelope["jti"]), "1", envelope["exp"], now) is not None:
            _deny("replay", f"envelope {envelope['jti']} was already used (replay)")
        if "ref" in intent:
            first = seen.put_if_absent(intent_key(intent["iss"], intent["ref"]), intent_hash, intent["exp"], now)
            if first is not None and first != intent_hash:
                _deny(
                    "duplicate_intent",
                    f"intent ref \"{intent['ref']}\" was already used by another intent from {intent['iss']}; "
                    "treat this as a duplicate",
                )

    return CheckActionResult(
        ok=True,
        status=200,
        card=card,
        intent=intent,
        envelope=envelope,
        grant=grant,
        needs_confirmation=scope_allowed(grant.get("confirm") or [], envelope["action"]),
    )


def _check_permission(
    card: Dict[str, Any],
    intent: Dict[str, Any],
    envelope: Dict[str, Any],
    grant: Dict[str, Any],
    now: float,
    country: Optional[str],
    amount: Optional[Dict[str, Any]],
) -> None:
    limits = grant.get("limits") or {}
    action = envelope["action"]
    purpose = intent["purpose"]

    if not scope_allowed(grant["scopes"], action):
        _deny("scope_denied", f"action \"{action}\" is not in the grant's scopes ({', '.join(grant['scopes'])})")
    if purpose not in card["purposes"]:
        _deny("purpose_not_in_card", f"purpose \"{purpose}\" is not in the card's purposes ({', '.join(card['purposes'])})")
    if limits.get("purposes") is not None and purpose not in limits["purposes"]:
        _deny("purpose_not_allowed", f"purpose \"{purpose}\" is not allowed by the grant ({', '.join(limits['purposes'])})")
    principal = card.get("principal")
    expected_principal = principal.get("id") if isinstance(principal, dict) and principal.get("id") is not None else card["operator"]["id"]
    if "on_behalf_of" in intent and intent["on_behalf_of"] != expected_principal:
        _deny(
            "principal_mismatch",
            f"the intent acts for {intent['on_behalf_of']}, but the card's principal is {expected_principal}",
        )
    if "channel" in intent:
        channel = intent["channel"]
        if card.get("channels") is not None and not any(c.get("type") == channel for c in card["channels"]):
            _deny("channel_not_allowed", f"channel \"{channel}\" is not listed in the card")
        if limits.get("channels") is not None and channel not in limits["channels"]:
            _deny("channel_not_allowed", f"channel \"{channel}\" is not allowed by the grant ({', '.join(limits['channels'])})")
    elif limits.get("channels") is not None:
        _deny("channel_not_allowed", "the grant limits channels, but the intent does not say which channel it uses")
    hours = limits.get("hours")
    if hours is not None and not within_hours(now, hours):
        _deny("outside_hours", f"the grant allows actions only {hours['from']}-{hours['to']} ({hours['tz']})")
    allowed_countries = limits.get("countries")
    if allowed_countries is not None:
        to = intent["to"]
        candidates = [country] if country else countries_of(to)
        if candidates is None:
            if to.get("type") in ("tel", "whatsapp"):
                _deny(
                    "country_not_allowed",
                    "the grant limits countries, but the counterparty's country cannot be determined (pass `country`)",
                )
        elif not any(c in allowed_countries for c in candidates):
            _deny(
                "country_not_allowed",
                f"the counterparty is in {'/'.join(candidates)}, but the grant allows only {', '.join(allowed_countries)}",
            )
    counterparties = limits.get("counterparties")
    if counterparties is not None and not any(same_counterparty(c, intent["to"]) for c in counterparties):
        _deny("counterparty_not_allowed", "the counterparty is not in the grant's counterparties list")
    max_amount = limits.get("max_amount")
    if max_amount is not None and amount:
        if amount.get("currency") != max_amount["currency"]:
            _deny("amount_exceeded", f"amount is in {amount.get('currency')}, but the grant allows {max_amount['currency']}")
        if amount["value"] > max_amount["value"]:
            _deny(
                "amount_exceeded",
                f"amount {amount['value']} exceeds the grant's max_amount {max_amount['value']} {max_amount['currency']}",
            )


def _matches_audience(to: Dict[str, Any], audience: Union[Dict[str, Any], str]) -> bool:
    if isinstance(audience, str):
        return to.get("type") == "avow" and to.get("value") == audience
    return same_counterparty(to, audience)


def intent_issuer(intent_jws: str) -> Optional[str]:
    """Decodes the issuer of an intent without verifying it (to pick the card to fetch)."""
    try:
        iss = decode(intent_jws)["payload"].get("iss")
        return iss if isinstance(iss, str) else None
    except Exception:
        return None
