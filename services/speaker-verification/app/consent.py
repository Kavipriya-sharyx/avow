"""Consent as an Avow receipt.

A consent receipt is a normal Avow receipt (spec section 8, typ avow-receipt+jwt) signed by the
operator who recorded the consent:

    action  = "consent.record"      outcome = "done"      exp = when the consent ends
    detail  = { "purpose": "speaker_verification", "customer_id": "...", "subject_ref": "staff_01" }
    confirmed_by / evidence = optional hashes (the person's contact, the consent statement)

It is checked before any audio is looked at. Every failure is a 403 {error, detail}.
The signature, version, dates and revocation are checked by the Avow SDK; the rest is checked here.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Optional

from avow import TYP, AvowError, hash as avow_hash, static_resolver
from avow import verify as avow_verify

from .customers import Customer
from .errors import ServiceError

ACTION = "consent.record"
PURPOSE = "speaker_verification"
MAX_RECEIPT_CHARS = 8000

_AVOW_CODE_TO_ERROR = {
    "expired": ("consent_expired", "the consent receipt has expired"),
    "revoked": ("consent_revoked", "the consent has been withdrawn"),
    "unknown_key": ("consent_untrusted_issuer", "the consent receipt was not signed by a key this customer trusts"),
}


@dataclass(frozen=True)
class Consent:
    jti: str
    sha256: str
    jws: str
    expires_at: int


def _deny(code: str, detail: str) -> ServiceError:
    return ServiceError(403, code, detail)


def check(jws: Optional[str], customer: Customer, subject_ref: str, *, max_days: int = 366, now: Optional[float] = None) -> Consent:
    jws = (jws or "").strip()
    if not jws:
        raise _deny("consent_required", "send the consent receipt for this speaker (an Avow receipt, action consent.record)")
    if len(jws) > MAX_RECEIPT_CHARS:
        raise _deny("consent_invalid", "the consent receipt is too large")
    at = time.time() if now is None else now
    try:
        result = avow_verify(
            jws,
            static_resolver(customer.issuers),
            now=at,
            expect_typ=TYP["receipt"],
            is_revoked=lambda _iss, jti: jti in customer.revoked,
        )
    except AvowError as e:
        code, detail = _AVOW_CODE_TO_ERROR.get(e.code, ("consent_invalid", f"the consent receipt is not valid ({e.code})"))
        raise _deny(code, detail) from None
    except Exception:
        raise _deny("consent_invalid", "the consent receipt could not be read") from None

    p = result["payload"]
    if result["header"]["iss"] not in customer.issuers:
        raise _deny("consent_untrusted_issuer", "the consent receipt was not issued by a party this customer trusts")
    if p.get("action") != ACTION or p.get("outcome") != "done":
        raise _deny("consent_invalid", f"the receipt must record consent: action {ACTION}, outcome done")
    detail = p.get("detail") if isinstance(p.get("detail"), dict) else {}
    if detail.get("purpose") != PURPOSE:
        raise _deny("consent_wrong_purpose", f"the consent is not for {PURPOSE}")
    if detail.get("customer_id") != customer.id:
        raise _deny("consent_wrong_customer", "the consent was given to another customer")
    if detail.get("subject_ref") != subject_ref:
        raise _deny("consent_wrong_subject", "the consent is for a different speaker")
    exp = p.get("exp")
    if not isinstance(exp, int):
        raise _deny("consent_invalid", "the consent receipt has no expiry (exp)")
    if exp - p["iat"] > max_days * 86400:
        raise _deny("consent_invalid", f"the consent lasts longer than the allowed {max_days} days")
    return Consent(p["jti"], avow_hash(jws), jws, exp)
