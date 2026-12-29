"""Runs every Avow Core 0.2 conformance vector, exactly as conformance/README.md says."""
from __future__ import annotations

import pytest

from avow import (
    AvowError,
    canonical_json,
    card_key_resolver,
    check_action,
    check_tool,
    contact_allowed,
    hash,
    limits_widening,
    memory_replay_store,
    scope_covers,
    static_resolver,
    tool_description_hash,
    verify,
    verify_grant_chain,
    verify_receipt_chain,
)

from conftest import load_domains, load_vectors

DOMAIN_RESOLVER = static_resolver(load_domains())


def resolver_for(file: dict):
    """Domain keys for orgs, card keys for agents (the cards are verified first)."""
    cards = [
        verify(jws, DOMAIN_RESOLVER, now=file["now"], expect_typ="avow-card+jwt")["payload"] for jws in file["cards"]
    ]
    return card_key_resolver(cards, DOMAIN_RESOLVER)


def _ids(vectors, key="id"):
    return [v[key] for v in vectors]


# ------------------------------------------------------------------ verify.json

VERIFY = load_vectors("verify.json")
VERIFY_RESOLVER = resolver_for(VERIFY)


@pytest.mark.parametrize("v", VERIFY["vectors"], ids=_ids(VERIFY["vectors"]))
def test_verify(v):
    now = v.get("now", VERIFY["now"])
    if v["expect"]["valid"]:
        assert verify(v["jws"], VERIFY_RESOLVER, now=now, expect_typ=v.get("expect_typ"))
    else:
        with pytest.raises(AvowError) as info:
            verify(v["jws"], VERIFY_RESOLVER, now=now, expect_typ=v.get("expect_typ"))
        assert info.value.code == v["expect"]["error"], info.value.message


# ------------------------------------------------------------ grant-chains.json

GRANTS = load_vectors("grant-chains.json")
GRANTS_RESOLVER = resolver_for(GRANTS)


@pytest.mark.parametrize("v", GRANTS["vectors"], ids=_ids(GRANTS["vectors"]))
def test_grant_chain(v):
    now = v.get("now", GRANTS["now"])
    card = verify(v["card"], GRANTS_RESOLVER, now=now, expect_typ="avow-card+jwt")["payload"]
    r = verify_grant_chain(v["chain"], GRANTS_RESOLVER, now=now, card=card)
    assert {"ok": r.ok, "error": r.code} == {"ok": v["expect"]["ok"], "error": v["expect"].get("error")}, r.reason
    if "effective_scopes" in v["expect"]:
        assert r.effective["scopes"] == v["expect"]["effective_scopes"]
    if "effective_exp" in v["expect"]:
        assert r.effective["exp"] == v["expect"]["effective_exp"]
    if "effective_limits" in v["expect"]:
        assert r.effective["limits"] == v["expect"]["effective_limits"]


# ------------------------------------------------------------ check-action.json

CHECK = load_vectors("check-action.json")
CHECK_RESOLVER = resolver_for(CHECK)


@pytest.mark.parametrize("v", CHECK["vectors"], ids=_ids(CHECK["vectors"]))
def test_check_action(v):
    seen = memory_replay_store()  # one store per vector, shared by its steps
    for i, step in enumerate(v["steps"]):
        r = check_action(
            envelope=step["envelope"],
            intent=step["intent"],
            grants=step["grants"],
            card=step["card"],
            body=step.get("body", ""),
            now=step.get("now", CHECK["now"]),
            resolve_key=CHECK_RESOLVER,
            seen=seen,
        )
        got = {"step": i, "status": r.status}
        want = {"step": i, "status": step["expect"]["status"]}
        if "error" in step["expect"]:
            got["error"] = r.code
            want["error"] = step["expect"]["error"]
        if "needs_confirmation" in step["expect"]:
            got["needs_confirmation"] = r.needs_confirmation
            want["needs_confirmation"] = step["expect"]["needs_confirmation"]
        assert got == want, r.reason


# ---------------------------------------------------------- receipt-chains.json

RECEIPTS = load_vectors("receipt-chains.json")
RECEIPTS_RESOLVER = resolver_for(RECEIPTS)


@pytest.mark.parametrize("v", RECEIPTS["vectors"], ids=_ids(RECEIPTS["vectors"]))
def test_receipt_chain(v):
    r = verify_receipt_chain(v["receipts"], RECEIPTS_RESOLVER, now=v.get("now", RECEIPTS["now"]))
    assert {"ok": r.ok, "broken_at": r.broken_at, "error": r.code} == {
        "ok": v["expect"]["ok"],
        "broken_at": v["expect"].get("broken_at"),
        "error": v["expect"].get("error"),
    }, r.reason
    if "head" in v["expect"]:
        assert r.head == v["expect"]["head"]


# -------------------------------------------------------------------- hash.json

HASHES = load_vectors("hash.json")


@pytest.mark.parametrize("v", HASHES["vectors"], ids=_ids(HASHES["vectors"]))
def test_hash(v):
    data = bytes.fromhex(v["input_hex"]) if "input_hex" in v else v["input"]
    assert hash(data) == v["expect"]


# ------------------------------------------------------------------- tools.json

TOOLS = load_vectors("tools.json")


def test_tools_card_verifies():
    verify(TOOLS["card"], DOMAIN_RESOLVER, now=TOOLS["now"], expect_typ="avow-card+jwt")


@pytest.mark.parametrize("v", TOOLS["canonical_json"], ids=_ids(TOOLS["canonical_json"]))
def test_canonical_json(v):
    assert canonical_json(v["input"]) == v["expect"]


@pytest.mark.parametrize("v", TOOLS["tool_hashes"], ids=_ids(TOOLS["tool_hashes"]))
def test_tool_hash(v):
    assert canonical_json(
        {"name": v["tool"]["name"], "description": v["tool"].get("description", ""), "inputSchema": v["tool"].get("inputSchema", {})}
    ) == v["canonical"]
    assert hash(v["canonical"]) == v["expect"]
    assert tool_description_hash(v["tool"]) == v["expect"]


@pytest.mark.parametrize("v", TOOLS["vectors"], ids=_ids(TOOLS["vectors"]))
def test_check_tool(v):
    card = verify(TOOLS["card"], DOMAIN_RESOLVER, now=TOOLS["now"], expect_typ="avow-card+jwt")["payload"]
    r = check_tool(card, v["tool"], server=v.get("server"))
    assert {"ok": r.ok, "error": r.code} == {"ok": v["expect"]["ok"], "error": v["expect"].get("error")}, r.reason


# ------------------------------------------------------------------ limits.json

LIMITS = load_vectors("limits.json")


@pytest.mark.parametrize("v", LIMITS["limits_widening"], ids=_ids(LIMITS["limits_widening"]))
def test_limits_widening(v):
    assert (limits_widening(v.get("child"), v.get("parent")) is not None) == v["expect"]["widened"]


@pytest.mark.parametrize("v", LIMITS["vectors"], ids=_ids(LIMITS["vectors"]))
def test_contact_allowed(v):
    assert contact_allowed(v["history"], v["limit"], LIMITS["now"]) == v["expect"]["allowed"]


# ----------------------------------------------------------------- actions.json

ACTIONS = load_vectors("actions.json")


@pytest.mark.parametrize("v", ACTIONS["scope_covers"], ids=_ids(ACTIONS["scope_covers"]))
def test_scope_covers(v):
    assert scope_covers(v["granted"], v["requested"]) is v["expect"]


def _guard_for(scopes, deny):
    """A real ActionGuard holding one grant with these scopes and this deny list."""
    from avow import create_card, create_grant, generate_key_pair
    from avow.guard import ActionGuard

    now = 1796113800
    agent, org = "avow:ops.example:agent:clerk", "avow:ops.example:org:ops"
    op, ag = generate_key_pair(), generate_key_pair()
    op_signer = {"private_jwk": op["private_jwk"], "kid": op["kid"], "iss": org}
    card = create_card(
        {
            "iat": now - 60, "sub": agent, "kind": "agent", "name": "Clerk",
            "operator": {"id": org, "name": "Ops"}, "principal": {"id": org, "name": "Ops"},
            "ai": True, "channels": [{"type": "https"}], "purposes": ["support"],
            "max_scopes": list(scopes), "keys": {"keys": [ag["public_jwk"]]},
        },
        op_signer,
    )
    grant = create_grant(
        {"iat": now - 60, "exp": now + 3600, "sub": agent, "scopes": list(scopes), "limits": {"deny": list(deny)}, "parent": None},
        op_signer,
    )
    return ActionGuard(
        grants=[grant], card=card,
        signer={"private_jwk": ag["private_jwk"], "kid": ag["kid"], "iss": agent},
        resolve_key=static_resolver({"ops.example": [op["public_jwk"]]}),
        clock=lambda: now,
    )


@pytest.mark.parametrize("v", ACTIONS["deny"], ids=_ids(ACTIONS["deny"]))
def test_action_deny(v):
    # Asks the real guard, so a bug in ActionGuard's deny handling fails this vector.
    from avow.guard import Action

    name, _, resource = v["action"].partition(":")
    decision = _guard_for(v["scopes"], v["deny"]).check(Action(name, resource or None))
    assert (decision.outcome != "deny") is v["expect_allowed"], decision.reason
    if not v["expect_allowed"]:
        assert decision.code == "scope_denied"


def test_every_vector_file_is_covered():
    import os

    from conftest import CONFORMANCE

    files = sorted(os.listdir(CONFORMANCE / "vectors"))
    assert files == sorted(
        ["verify.json", "grant-chains.json", "check-action.json", "receipt-chains.json", "hash.json", "tools.json", "limits.json", "actions.json"]
    )
