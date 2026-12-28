"""Avow: the Python SDK for the Avow trust protocol (Avow Core 0.2).

Agent Cards, Intents, Grants, Envelopes and Receipts, signed as compact JWS
with Ed25519. A port of the TypeScript reference SDK (@avowprotocol/sdk).
"""
from __future__ import annotations

from .check import check_action, status_for
from .constants import (
    ALL_TYPS,
    BASES,
    CARD_KINDS,
    COUNTERPARTY_TYPES,
    DEFAULT_ENVELOPE_TTL_SECONDS,
    DEFAULT_INTENT_TTL_SECONDS,
    DELEGATE_SCOPE,
    MAX_DISPLAY_LENGTH,
    MAX_IAT_SKEW_SECONDS,
    OUTCOMES,
    PURPOSES,
    SCOPES,
    SUPPORTED_VERSIONS,
    TYP,
    VERSION,
)
from .countries import calling_code_countries
from .decode import decode
from .errors import AvowError, is_avow_error
from .grants import assert_grant_chain, verify_grant_chain
from .hash import hash, hash_ref, is_hash
from .http import HEADER, avow_headers, read_avow_headers, verify_http_request
from .ids import format_avow_id, is_avow_id, parse_avow_id
from .keys import find_key, generate_key_pair, public_jwk_of, thumbprint
from .limits import contact_allowed, countries_of, limits_widening, merge_limits, within_hours
from .receipts import verify_receipt_chain
from .replay import MemoryReplayStore, ReplayStore, memory_replay_store
from .resolvers import (
    card_key_resolver,
    chain_resolvers,
    is_fetchable_domain,
    static_resolver,
    well_known_card_resolver,
    well_known_card_url,
    well_known_jwks_url,
    well_known_resolver,
    well_known_revocations,
)
from .scopes import is_valid_scope, scope_allowed, scope_covers, scopes_not_covered
from .sign import create_card, create_envelope, create_grant, create_intent, create_receipt, sign_object
from .tools import canonical_json, check_tool, tool_description_hash
from .types import (
    CheckActionResult,
    CheckToolResult,
    GrantChainResult,
    KeyResolver,
    ReceiptChainResult,
    RevocationChecker,
    Signer,
)
from .validate import validate_payload
from .verify import try_verify, verify

__version__ = "0.4.4"

__all__ = [
    "ALL_TYPS", "BASES", "CARD_KINDS", "COUNTERPARTY_TYPES", "DEFAULT_ENVELOPE_TTL_SECONDS",
    "DEFAULT_INTENT_TTL_SECONDS", "DELEGATE_SCOPE", "MAX_DISPLAY_LENGTH", "MAX_IAT_SKEW_SECONDS",
    "OUTCOMES", "PURPOSES", "SCOPES", "SUPPORTED_VERSIONS", "TYP", "VERSION",
    "AvowError", "is_avow_error",
    "hash", "is_hash", "hash_ref",
    "parse_avow_id", "is_avow_id", "format_avow_id",
    "generate_key_pair", "public_jwk_of", "thumbprint", "find_key",
    "decode",
    "sign_object", "create_card", "create_intent", "create_grant", "create_envelope", "create_receipt",
    "verify", "try_verify", "validate_payload",
    "is_valid_scope", "scope_covers", "scope_allowed", "scopes_not_covered",
    "within_hours", "limits_widening", "merge_limits", "countries_of", "contact_allowed",
    "canonical_json", "tool_description_hash", "check_tool", "calling_code_countries",
    "verify_grant_chain", "assert_grant_chain", "verify_receipt_chain",
    "memory_replay_store", "MemoryReplayStore", "ReplayStore",
    "well_known_resolver", "static_resolver", "card_key_resolver", "chain_resolvers",
    "well_known_card_resolver", "is_fetchable_domain", "well_known_revocations", "well_known_jwks_url", "well_known_card_url",
    "check_action", "status_for",
    "HEADER", "avow_headers", "read_avow_headers", "verify_http_request",
    "Signer", "KeyResolver", "RevocationChecker",
    "GrantChainResult", "ReceiptChainResult", "CheckActionResult", "CheckToolResult",
    "__version__",
]
