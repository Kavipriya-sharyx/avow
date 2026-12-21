"""Avow errors with stable, machine-readable codes (mirrors errors.ts)."""
from __future__ import annotations

ERROR_CODES = frozenset(
    [
        # Parsing and signature (§3.3)
        "malformed", "bad_alg", "bad_typ", "missing_kid", "iss_mismatch", "unknown_key",
        "key_fetch_failed", "bad_signature", "bad_version", "iat_in_future", "expired",
        "missing_exp", "invalid_payload", "revoked",
        # Grant chains (§6)
        "chain_empty", "chain_broken", "chain_incomplete", "delegation_iss_mismatch",
        "delegation_not_allowed", "scope_widened", "limit_widened", "exp_widened",
        "untrusted_root", "sub_mismatch", "exceeds_card_scopes",
        # Action checks (§7, §9.1)
        "missing_header", "issuer_mismatch", "intent_mismatch", "grant_mismatch",
        "body_mismatch", "audience_mismatch", "scope_denied", "purpose_not_in_card",
        "purpose_not_allowed", "channel_not_allowed", "outside_hours", "country_not_allowed",
        "counterparty_not_allowed", "amount_exceeded", "principal_mismatch", "replay",
        "duplicate_intent",
        # Receipt chains (§8)
        "log_mismatch", "seq_gap", "prev_mismatch",
        # Tool descriptions (§4.1)
        "tool_not_listed", "tool_mismatch",
    ]
)


class AvowError(Exception):
    """An Avow failure. ``code`` is one of the shared conformance error codes."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message

    def __repr__(self) -> str:
        return f"AvowError({self.code!r}, {self.message!r})"


def is_avow_error(err: object) -> bool:
    return isinstance(err, AvowError)


def to_avow_error(err: BaseException, fallback: str = "malformed") -> AvowError:
    """Wraps unknown errors so callers always get a code and a readable message."""
    if isinstance(err, AvowError):
        return err
    return AvowError(fallback, str(err))
