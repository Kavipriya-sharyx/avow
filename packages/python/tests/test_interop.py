"""Interop with the TypeScript reference SDK: Python-signed objects verify there and vice versa."""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

import avow
from avow import (
    canonical_json,
    card_key_resolver,
    check_action,
    create_card,
    create_envelope,
    create_grant,
    create_intent,
    create_receipt,
    decode,
    generate_key_pair,
    hash,
    memory_replay_store,
    static_resolver,
    tool_description_hash,
    verify,
    verify_grant_chain,
    verify_receipt_chain,
)

from conftest import ROOT

SDK = ROOT / "packages" / "sdk" / "dist" / "index.js"
HELPER = Path(__file__).with_name("interop_node.mjs")
NODE = shutil.which("node")

pytestmark = pytest.mark.skipif(
    NODE is None or not SDK.exists(), reason="node or packages/sdk/dist is not available"
)

NOW = 1796113800  # 2026-12-01 14:00 in Asia/Kolkata


def node(req: dict) -> dict:
    proc = subprocess.run(
        [NODE, str(HELPER)],
        input=json.dumps({"sdk": str(SDK), **req}),
        capture_output=True,
        text=True,
        encoding="utf-8",  # Windows defaults to the ANSI code page
        cwd=str(ROOT),
        timeout=60,
    )
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr)
    return json.loads(proc.stdout)


def make_signer(iss: str) -> dict:
    k = generate_key_pair()
    return {"private_jwk": k["private_jwk"], "public_jwk": k["public_jwk"], "kid": k["kid"], "iss": iss}


def node_signer(s: dict) -> dict:
    return {"privateJwk": s["private_jwk"], "kid": s["kid"], "iss": s["iss"]}


def test_python_objects_verify_in_typescript():
    operator = make_signer("avow:ops.example:org:ops")
    principal = make_signer("avow:clinic.example:org:clinic")
    agent = make_signer("avow:ops.example:agent:mira")
    helper = make_signer("avow:ops.example:agent:helper")

    def card_for(sub: str, key: dict) -> str:
        return create_card(
            {
                "iat": NOW - 86400,
                "jti": "card-" + sub.split(":")[-1],
                "sub": sub,
                "kind": "agent",
                "name": sub.split(":")[-1],
                "operator": {"id": operator["iss"], "name": "Ops"},
                "principal": {"id": principal["iss"], "name": "Clinic"},
                "ai": True,
                "channels": [{"type": "voice"}, {"type": "https"}],
                "purposes": ["appointment", "support"],
                "max_scopes": ["message.send", "booking.*", "agent.delegate"],
                "keys": {"keys": [key]},
                "display": "Mira books appointments. ✓ ünïcode \U0001F9B7 \"quoted\" \\ \u0001",
            },
            operator,
        )

    helper_card = card_for(helper["iss"], helper["public_jwk"])
    agent_card = card_for(agent["iss"], agent["public_jwk"])
    root = create_grant(
        {
            "iat": NOW - 3600,
            "jti": "g-root",
            "exp": NOW + 86400,
            "sub": agent["iss"],
            "scopes": ["booking.*", "message.send", "agent.delegate"],
            "limits": {
                "purposes": ["appointment", "support"],
                "hours": {"tz": "Asia/Kolkata", "from": "09:00", "to": "18:00"},
                "countries": ["IN"],
                "max_amount": {"value": 1500.5, "currency": "INR"},
            },
            "confirm": ["booking.create"],
        },
        principal,
    )
    child = create_grant(
        {
            "iat": NOW - 60,
            "jti": "g-child",
            "exp": NOW + 3600,
            "sub": helper["iss"],
            "scopes": ["booking.request", "booking.create"],
            "parent": root,
            "limits": {"max_contacts_per_person": {"count": 2, "days": 7}},
        },
        agent,
    )
    intent = create_intent(
        {
            "iat": NOW - 10,
            "jti": "i-1",
            "to": {"type": "tel", "value": "+919876543210"},
            "purpose": "appointment",
            "on_behalf_of": principal["iss"],
            "channel": "voice",
            "ref": "appt-42",
            "grant": child,
        },
        helper,
    )
    body = '{"slot":"2026-12-22T10:00+05:30","note":"Größe \U0001F9B7"}'
    envelope = create_envelope(
        {
            "iat": NOW - 5,
            "jti": "e-1",
            "nonce": "n-1",
            "to": {"type": "tel", "value": "+919876543210"},
            "intent": intent,
            "grant": child,
            "action": "booking.create",
            "body": body,
        },
        helper,
    )
    r1 = create_receipt(
        {"iat": NOW - 4, "jti": "r-1", "action": "booking.create", "outcome": "done", "envelope": envelope, "intent": intent, "grant": child},
        operator,
    )
    r2 = create_receipt(
        {"iat": NOW - 3, "jti": "r-2", "action": "message.send", "outcome": "done", "detail": {"n": 1e21, "f": 0.1, "i": 1.0}},
        operator,
        r1,
    )
    r3 = create_receipt({"iat": NOW - 2, "jti": "r-3", "action": "message.send", "outcome": "failed"}, operator, r2)

    domains = {"ops.example": [operator["public_jwk"]], "clinic.example": [principal["public_jwk"]]}
    objects = {"card": helper_card, "agent_card": agent_card, "root": root, "child": child, "intent": intent,
               "envelope": envelope, "r1": r1, "r2": r2, "r3": r3}
    signers = {"card": operator, "agent_card": operator, "root": principal, "child": agent, "intent": helper,
               "envelope": helper, "r1": operator, "r2": operator, "r3": operator}
    resign = {}
    for name, jws in objects.items():
        d = decode(jws)
        resign[name] = {"typ": d["header"]["typ"], "payload": d["payload"], "signer": node_signer(signers[name])}

    res = node(
        {
            "op": "verify_world",
            "world": {
                "now": NOW, "domains": domains, "card": helper_card, "agent_card": agent_card, "objects": objects, "grants": [child, root],
                "receipts": [r1, r2, r3], "envelope": envelope, "intent": intent, "body": body, "resign": resign,
            },
        }
    )
    for name, r in res["objects"].items():
        assert r["ok"], (name, r)
        assert r["payload"] == decode(objects[name])["payload"]
    assert res["chain"]["ok"], res["chain"]
    assert res["chain"]["effective"]["limits"]["max_contacts_per_person"] == {"count": 2, "days": 7}
    assert res["receipts"] == {"ok": True, "code": None, "head": hash(r3)}
    assert res["checks"][0] == {"ok": True, "status": 200, "code": None, "needsConfirmation": True}
    assert res["checks"][1]["code"] == "replay"
    # Byte-identical signing: same payload, same key -> same JWS in both SDKs.
    for name, jws in objects.items():
        assert res["resigned"][name] == jws, name


def test_typescript_objects_verify_in_python():
    w = node({"op": "make_world", "now": NOW})
    resolve_key = static_resolver(w["domains"])
    card = verify(w["helperCard"], resolve_key, now=NOW, expect_typ="avow-card+jwt")["payload"]
    agent_card = verify(w["card"], resolve_key, now=NOW, expect_typ="avow-card+jwt")["payload"]
    assert agent_card["display"].endswith("ünïcode")
    keys = card_key_resolver([card, agent_card], resolve_key)
    for jws in [w["intent"], w["envelope"], *w["grants"], *w["receipts"]]:
        verify(jws, keys, now=NOW)

    chain = verify_grant_chain(w["grants"], keys, now=NOW, card=card)
    assert chain.ok, chain.reason
    assert chain.effective["confirm"] == ["booking.create"]
    assert chain.effective["limits"]["max_amount"] == {"value": 1500.5, "currency": "INR"}

    receipts = verify_receipt_chain(w["receipts"], keys, now=NOW)
    assert receipts.ok and receipts.head == w["heads"]["receipts"]
    assert decode(w["receipts"][1])["payload"]["prev"] == hash(w["receipts"][0])

    seen = memory_replay_store()
    r = check_action(
        envelope=w["envelope"], intent=w["intent"], grants=w["grants"], card=w["helperCard"],
        body=w["body"], resolve_key=card_key_resolver(agent_card, resolve_key), now=NOW, seen=seen,
    )
    assert (r.ok, r.status, r.needs_confirmation) == (True, 200, True), r.reason
    again = check_action(
        envelope=w["envelope"], intent=w["intent"], grants=w["grants"], card=w["helperCard"],
        body=w["body"], resolve_key=card_key_resolver(agent_card, resolve_key), now=NOW, seen=seen,
    )
    assert (again.status, again.code) == (401, "replay")
    tampered = check_action(
        envelope=w["envelope"], intent=w["intent"], grants=w["grants"], card=w["helperCard"],
        body=w["body"] + " ", resolve_key=card_key_resolver(agent_card, resolve_key), now=NOW,
    )
    assert tampered.code == "body_mismatch"


def test_canonical_json_and_tool_hashes_match_typescript():
    values = [
        {"b": [1, 2.5, -0.0, 1e-7, 1e21, 123456789012345680000, 5e-324], "a": {"é": "x", "\U0001F600": 1, "דּ": 2}},
        {"nested": {"z": None, "y": True, "x": [{}, [], ""]}, "ctrl": "\u0000\u001f\u007f "},
        "plain",
        [0.1, 0.2, 0.30000000000000004, 100.0, 1.5e300],
    ]
    tools = [
        {"name": "crm_lookup", "description": "Look up a contact", "inputSchema": {"type": "object", "properties": {"phone": {"type": "string"}}}},
        {"name": "no_desc"},
        {"name": "unicode", "description": "Résumé \U0001F4C4", "inputSchema": {"b": 1, "a": 2}, "extra": "ignored"},
    ]
    res = node({"op": "canonical", "values": values, "tools": tools})
    for v, got in zip(values, res["out"]):
        assert canonical_json(v) == got["json"]
        assert hash(canonical_json(v)) == got["hash"]
    assert [tool_description_hash(t) for t in tools] == res["tools"]


def test_a2a_messages_cross_check_both_ways():
    from avow import a2a_message_body, attach_to_a2a_message, check_a2a_message

    operator = make_signer("avow:ops.example:org:ops")
    principal = make_signer("avow:clinic.example:org:clinic")
    agent = make_signer("avow:ops.example:agent:mira")
    receiver = "avow:hospital.example:agent:frontdesk"
    domains = {"ops.example": [operator["public_jwk"]], "clinic.example": [principal["public_jwk"]]}
    card = create_card(
        {
            "iat": NOW - 86400, "sub": agent["iss"], "kind": "agent", "name": "mira",
            "operator": {"id": operator["iss"], "name": "Ops"}, "principal": {"id": principal["iss"], "name": "Clinic"},
            "ai": True, "channels": [{"type": "https"}], "purposes": ["appointment"],
            "max_scopes": ["booking.*"], "keys": {"keys": [agent["public_jwk"]]},
        },
        operator,
    )
    grant = create_grant({"iat": NOW - 3600, "exp": NOW + 86400, "sub": agent["iss"], "scopes": ["booking.*"]}, principal)
    to = {"type": "avow", "value": receiver}
    intent = create_intent({"iat": NOW - 5, "to": to, "purpose": "appointment", "channel": "https", "ref": "a2a-1", "grant": grant, "on_behalf_of": principal["iss"]}, agent)
    message = {
        "messageId": "msg-ü-1",
        "role": "ROLE_USER",
        "parts": [{"text": "Größe \U0001F9B7 \"quoted\""}, {"data": {"slot": "2026-12-22T10:00+05:30", "n": 1.5, "b": True, "z": None}}],
    }

    # Python signs, TypeScript checks.
    env = create_envelope({"to": to, "intent": intent, "grant": grant, "action": "booking.request", "body": a2a_message_body(message), "iat": NOW - 1}, agent)
    signed = attach_to_a2a_message(message, {"envelope": env, "intent": intent, "grants": [grant], "card": card})
    res = node({"op": "a2a_check", "message": signed, "card": card, "domains": domains, "now": NOW, "audience": receiver})
    assert res["body"] == a2a_message_body(message)
    assert (res["ok"], res["status"], res["code"]) == (True, 200, None)

    # TypeScript signs, Python checks.
    res = node({"op": "a2a_sign", "signer": agent, "to": to, "intent": intent, "grant": grant, "card": card, "action": "booking.request", "message": message, "now": NOW})
    resolve = card_key_resolver(decode(card)["payload"], static_resolver(domains))
    r = check_a2a_message(res["message"], resolve, now=NOW, audience=receiver)
    assert (r.ok, r.status, r.code) == (True, 200, None)
