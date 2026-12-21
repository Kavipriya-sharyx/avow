"""Grant delegation chains (§6.2) (mirrors grants.ts)."""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence

from .constants import DELEGATE_SCOPE, TYP
from .encoding import now_seconds
from .errors import AvowError, to_avow_error
from .hash import hash
from .limits import limits_widening, merge_limits
from .scopes import scope_allowed, scopes_not_covered
from .types import GrantChainResult, KeyResolver, RevocationChecker
from .verify import verify


def _fail(code: str, reason: str) -> GrantChainResult:
    return GrantChainResult(ok=False, code=code, reason=reason)


def _label(i: int) -> str:
    return "grant[0] (leaf)" if i == 0 else f"grant[{i}]"


def _card_roots(card: Dict[str, Any]) -> List[str]:
    ids = [
        (card.get("principal") or {}).get("id") if isinstance(card.get("principal"), dict) else None,
        (card.get("operator") or {}).get("id") if isinstance(card.get("operator"), dict) else None,
        card.get("iss"),
    ]
    out: List[str] = []
    for x in ids:
        if isinstance(x, str) and x not in out:
            out.append(x)
    return out


def _effective_grant(grants: List[Dict[str, Any]]) -> Dict[str, Any]:
    limits: Dict[str, Any] = {}
    confirm: List[str] = []
    for g in reversed(grants):
        limits = merge_limits(limits, g.get("limits") or {})
        for s in g.get("confirm") or []:
            if s not in confirm:
                confirm.append(s)
    leaf = grants[0]
    out = dict(leaf)
    out["exp"] = min(g["exp"] for g in grants)
    out["limits"] = limits
    out["confirm"] = confirm
    return out


def verify_grant_chain(
    chain: Sequence[str],
    resolve_key: KeyResolver,
    now: Optional[float] = None,
    card: Optional[Dict[str, Any]] = None,
    trusted_roots: Optional[Sequence[str]] = None,
    is_revoked: Optional[RevocationChecker] = None,
) -> GrantChainResult:
    """Verifies a grant and its delegation chain (§6.2), leaf first.

    Checks every signature and lifetime, parent hashes, iss = parent's sub, the
    parent holds agent.delegate (or a wildcard covering it), scopes subset,
    limits not looser, exp not later, and a root issued by the principal or
    operator. With a (verified) ``card`` payload: leaf sub = card sub and scopes
    within the card's max_scopes.
    """
    if not isinstance(chain, (list, tuple)) or len(chain) == 0:
        return _fail("chain_empty", "no grant was given")
    if now is None:
        now = now_seconds()

    grants: List[Dict[str, Any]] = []
    for i, jws in enumerate(chain):
        try:
            grants.append(verify(jws, resolve_key, now=now, expect_typ=TYP["grant"], is_revoked=is_revoked)["payload"])
        except Exception as err:
            e = to_avow_error(err)
            return _fail(e.code, f"{_label(i)}: {e.message}")

    for i, child in enumerate(grants):
        is_last = i == len(grants) - 1
        if child.get("parent") is None:
            if not is_last:
                return _fail("chain_broken", f"{_label(i)} has no parent, but more grants follow it in the chain")
            continue
        if is_last:
            return _fail(
                "chain_incomplete",
                f"{_label(i)} is delegated (it has a parent), but the parent grant was not provided",
            )
        parent = grants[i + 1]
        if hash(chain[i + 1]) != child["parent"]:
            return _fail("chain_broken", f"{_label(i)}.parent does not match the hash of {_label(i + 1)}")
        if child["iss"] != parent["sub"]:
            return _fail(
                "delegation_iss_mismatch",
                f"{_label(i)} was issued by {child['iss']}, but its parent was granted to {parent['sub']}",
            )
        if not scope_allowed(parent["scopes"], DELEGATE_SCOPE):
            return _fail(
                "delegation_not_allowed",
                f"{_label(i + 1)} does not include {DELEGATE_SCOPE}, so it cannot be delegated",
            )
        extra = scopes_not_covered(child["scopes"], parent["scopes"])
        if extra:
            return _fail("scope_widened", f"{_label(i)} adds scopes the parent does not have: {', '.join(extra)}")
        looser = limits_widening(child.get("limits") or {}, parent.get("limits") or {})
        if looser:
            return _fail("limit_widened", f"{_label(i)}: {looser}")
        if child["exp"] > parent["exp"]:
            return _fail("exp_widened", f"{_label(i)} expires after its parent")

    root = grants[-1]
    leaf = grants[0]
    roots = list(trusted_roots) if trusted_roots is not None else (_card_roots(card) if card else None)
    if roots is not None and root["iss"] not in roots:
        return _fail(
            "untrusted_root",
            f"the root grant was issued by {root['iss']}, which is not the principal or operator ({', '.join(roots)})",
        )
    if card:
        if leaf["sub"] != card.get("sub"):
            return _fail("sub_mismatch", f"the grant is for {leaf['sub']}, but the card describes {card.get('sub')}")
        extra = scopes_not_covered(leaf["scopes"], card.get("max_scopes") or [])
        if extra:
            return _fail(
                "exceeds_card_scopes",
                f"the grant gives scopes beyond the card's max_scopes: {', '.join(extra)}",
            )

    return GrantChainResult(ok=True, effective=_effective_grant(grants), grants=grants)


def assert_grant_chain(
    chain: Sequence[str],
    resolve_key: KeyResolver,
    now: Optional[float] = None,
    card: Optional[Dict[str, Any]] = None,
    trusted_roots: Optional[Sequence[str]] = None,
    is_revoked: Optional[RevocationChecker] = None,
) -> Dict[str, Any]:
    """Like verify_grant_chain, but returns the effective grant or raises an AvowError."""
    r = verify_grant_chain(chain, resolve_key, now=now, card=card, trusted_roots=trusted_roots, is_revoked=is_revoked)
    if not r.ok:
        raise AvowError(r.code or "chain_broken", r.reason or "invalid grant chain")
    return r.effective  # type: ignore[return-value]
