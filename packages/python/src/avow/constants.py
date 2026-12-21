"""Protocol constants (mirrors packages/sdk/src/constants.ts)."""
from __future__ import annotations

#: The version written into new objects (§3.3).
VERSION = "avow/0.2"
#: Versions a verifier accepts (§3.4). Objects of every listed version are checked with the 0.2 rules.
SUPPORTED_VERSIONS = ("avow/0.1", "avow/0.2")

TYP = {
    "card": "avow-card+jwt",
    "intent": "avow-intent+jwt",
    "grant": "avow-grant+jwt",
    "envelope": "avow-env+jwt",
    "receipt": "avow-receipt+jwt",
}
ALL_TYPS = tuple(TYP.values())

#: Purpose codes (§5.3). ``political`` was added in 0.2.
PURPOSES = (
    "appointment",
    "booking",
    "support",
    "sales_followup",
    "sales_cold",
    "payment_reminder",
    "payment_collection",
    "payment_initiate",
    "verification",
    "notification",
    "survey",
    "recruitment",
    "delivery",
    "claim",
    "emergency",
    "government_service",
    "research",
    "data_exchange",
    "delegation",
    "political",
)

#: Well-known scopes (§6.1). Scopes are an open set of dotted verbs; this list is for discovery.
SCOPES = (
    "message.send",
    "call.place",
    "booking.request",
    "booking.create",
    "callback.schedule",
    "payment.initiate",
    "payment.refund",
    "data.read",
    "data.write",
    "agent.delegate",
    "optout.record",
)

BASES = (
    "request",
    "consent",
    "contract",
    "legal_obligation",
    "vital_interest",
    "legitimate_interest",
)

OUTCOMES = ("done", "denied", "failed", "duplicate", "cancelled")

COUNTERPARTY_TYPES = ("tel", "email", "whatsapp", "avow", "url")

CARD_KINDS = ("agent", "machine")

#: Maximum allowed clock skew for ``iat`` (§3.3 step 4).
MAX_IAT_SKEW_SECONDS = 300
#: Default and recommended maximum envelope lifetime (§7).
DEFAULT_ENVELOPE_TTL_SECONDS = 300
#: Default intent lifetime when ``exp`` is not given.
DEFAULT_INTENT_TTL_SECONDS = 3600
MAX_DISPLAY_LENGTH = 280
#: The scope a grant needs before it can have a delegated child grant (§6.2).
DELEGATE_SCOPE = "agent.delegate"
