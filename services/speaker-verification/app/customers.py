"""Customers (tenants): who may call, and whose consent receipts are trusted.

Loaded from a JSON secret file, never from the repository:

    { "cust_acme": {
        "token_sha256": "<sha256 of the customer's API token, hex>",
        "consent_issuers": { "avow:acme.example:org:acme": { "keys": [ <public JWK>, ... ] } },
        "revoked_consents": [ "<jti>", ... ]
    } }
"""

from __future__ import annotations

import hashlib
import hmac
import json
import re
from dataclasses import dataclass, field
from typing import Any, Dict, FrozenSet, Optional

CUSTOMER_ID = re.compile(r"[a-z0-9][a-z0-9_-]{0,47}")  # also the Vault key name suffix
HEX64 = re.compile(r"[0-9a-f]{64}")


@dataclass(frozen=True)
class Customer:
    id: str
    token_sha256: str
    issuers: Dict[str, Dict[str, Any]] = field(default_factory=dict)  # Avow ID -> JWK set
    revoked: FrozenSet[str] = frozenset()


class Customers:
    def __init__(self, items: Dict[str, Customer]):
        self._items = dict(items)

    def __len__(self) -> int:
        return len(self._items)

    def get(self, customer_id: str) -> Optional[Customer]:
        return self._items.get(customer_id)

    def by_token(self, token: str) -> Optional[Customer]:
        """Looks at every customer, so the time taken does not show which one matched."""
        digest = hashlib.sha256(token.encode()).hexdigest()
        found = None
        for c in self._items.values():
            if hmac.compare_digest(digest, c.token_sha256):
                found = c
        return found

    @classmethod
    def from_dict(cls, raw: Dict[str, Any]) -> "Customers":
        items: Dict[str, Customer] = {}
        for cid, entry in raw.items():
            if not CUSTOMER_ID.fullmatch(cid):
                raise ValueError(f"customer id {cid!r}: use lowercase letters, digits, '_' or '-' (max 48)")
            token = str(entry.get("token_sha256", "")).lower()
            if not HEX64.fullmatch(token):
                raise ValueError(f"customer {cid}: token_sha256 must be 64 hex characters")
            issuers = entry.get("consent_issuers") or {}
            if not isinstance(issuers, dict) or not all(isinstance(v, dict) and isinstance(v.get("keys"), list) for v in issuers.values()):
                raise ValueError(f"customer {cid}: consent_issuers must map an Avow ID to a JWK set")
            items[cid] = Customer(cid, token, issuers, frozenset(str(j) for j in entry.get("revoked_consents") or []))
        return cls(items)

    @classmethod
    def from_file(cls, path: str) -> "Customers":
        with open(path, "r", encoding="utf-8") as f:
            return cls.from_dict(json.load(f))
