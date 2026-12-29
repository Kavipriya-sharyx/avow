"""A2A 1.0 binding (AP-0003), mirroring packages/sdk/test/a2a.test.ts."""
from __future__ import annotations

import json

import pytest

from avow import (
    A2A_EXTENSION_URI,
    a2a_message_body,
    attach_a2a_receipt,
    attach_to_a2a_message,
    card_key_resolver,
    check_a2a_message,
    create_card,
    create_envelope,
    create_grant,
    create_intent,
    create_receipt,
    decode,
    find_a2a_extension,
    generate_key_pair,
    hash,
    memory_replay_store,
    read_a2a_payload,
    static_resolver,
    verify,
    with_a2a_extension,
)

NOW = 1796113800
OPERATOR = "avow:ops.example:org:ops"
PRINCIPAL = "avow:clinic.example:org:clinic"
AGENT = "avow:ops.example:agent:mira"
RECEIVER = "avow:hospital.example:agent:frontdesk"

HOSPITAL_AGENT_CARD = {
    "name": "Front desk",
    "description": "Books outpatient appointments",
    "supportedInterfaces": [{"url": "https://hospital.example/a2a", "protocolBinding": "JSONRPC", "protocolVersion": "1.0"}],
    "version": "1.0.0",
    "capabilities": {"streaming": False, "extensions": [{"uri": "https://example.com/ext/other/v1", "required": False}]},
    "defaultInputModes": ["text/plain"],
    "defaultOutputModes": ["text/plain"],
    "skills": [{"id": "book", "name": "Book appointment", "description": "Books a slot", "tags": ["booking"]}],
}

USER_MESSAGE = {
    "messageId": "msg-1",
    "contextId": "ctx-1",
    "role": "ROLE_USER",
    "parts": [{"text": "Book Dr Rao, Tuesday 10:00, for patient ref 4411"}],
}


def signer(iss):
    k = generate_key_pair()
    return {"private_jwk": k["private_jwk"], "public_jwk": k["public_jwk"], "kid": k["kid"], "iss": iss}


@pytest.fixture()
def world():
    op, pr, ag = signer(OPERATOR), signer(PRINCIPAL), signer(AGENT)
    domains = {"ops.example": [op["public_jwk"]], "clinic.example": [pr["public_jwk"]]}
    card = create_card(
        {
            "iat": NOW - 86400, "sub": AGENT, "kind": "agent", "name": "mira",
            "operator": {"id": OPERATOR, "name": "Ops"}, "principal": {"id": PRINCIPAL, "name": "Clinic"},
            "ai": True, "channels": [{"type": "https"}], "purposes": ["appointment"],
            "max_scopes": ["booking.*"], "keys": {"keys": [ag["public_jwk"]]},
        },
        op,
    )
    grant = create_grant(
        {"iat": NOW - 3600, "exp": NOW + 86400, "sub": AGENT, "scopes": ["booking.*"], "limits": {"purposes": ["appointment"]}, "parent": None},
        pr,
    )
    to = {"type": "avow", "value": RECEIVER}
    intent = create_intent(
        {"iat": NOW - 5, "to": to, "purpose": "appointment", "channel": "https", "ref": "a2a-lead-1", "grant": grant, "on_behalf_of": PRINCIPAL},
        ag,
    )
    resolve = card_key_resolver(decode(card)["payload"], static_resolver(domains))

    def sign(message):
        env = create_envelope({"to": to, "intent": intent, "grant": grant, "action": "booking.request", "body": a2a_message_body(message), "iat": NOW - 1}, ag)
        return attach_to_a2a_message(message, {"envelope": env, "intent": intent, "grants": [grant], "card": card})

    return {"op": op, "agent": ag, "domains": domains, "card": card, "grant": grant, "intent": intent, "to": to, "resolve": resolve, "sign": sign}


def test_declares_and_finds_the_extension():
    params = {"id": RECEIVER, "card": "https://hospital.example/.well-known/avow/agents/frontdesk.jwt", "card_hash": hash("card")}
    card = with_a2a_extension(HOSPITAL_AGENT_CARD, params)
    exts = card["capabilities"]["extensions"]
    assert [e["uri"] for e in exts] == ["https://example.com/ext/other/v1", A2A_EXTENSION_URI]
    assert exts[1]["required"] is False
    assert find_a2a_extension(card) == params
    assert len(with_a2a_extension(card, params)["capabilities"]["extensions"]) == 2
    assert find_a2a_extension(HOSPITAL_AGENT_CARD) is None
    assert len(HOSPITAL_AGENT_CARD["capabilities"]["extensions"]) == 1  # the input card is not changed


def test_signed_message_passes_and_reply_carries_receipt(world):
    msg = world["sign"](USER_MESSAGE)
    assert msg["extensions"] == [A2A_EXTENSION_URI]
    assert check_a2a_message(msg, world["resolve"], now=NOW, seen=memory_replay_store(), audience=RECEIVER).ok

    env = read_a2a_payload(msg)["envelope"]
    receipt = create_receipt({"iat": NOW, "action": "booking.request", "outcome": "done", "envelope": env}, world["agent"])
    reply = attach_a2a_receipt({"messageId": "msg-2", "role": "ROLE_AGENT", "parts": [{"text": "Booked"}]}, receipt)
    assert reply["extensions"] == [A2A_EXTENSION_URI]
    back = verify(read_a2a_payload(reply)["receipt"], world["resolve"], now=NOW)["payload"]
    assert back["outcome"] == "done" and back["envelope"] == hash(env)

    task = attach_a2a_receipt({"id": "task-1", "status": {"state": "TASK_STATE_COMPLETED"}}, receipt)
    assert "extensions" not in task and read_a2a_payload(task)["receipt"] == receipt


def test_survives_reserialisation(world):
    msg = world["sign"](USER_MESSAGE)
    reordered = json.loads(json.dumps({"taskId": "task-9", **msg, "role": "user"}, sort_keys=True))
    assert check_a2a_message(reordered, world["resolve"], now=NOW).ok


def test_refuses_changed_replayed_misaddressed_or_empty(world):
    msg = world["sign"](USER_MESSAGE)
    tampered = {**msg, "parts": [{"text": "Cancel every appointment for patient ref 4411"}]}
    r = check_a2a_message(tampered, world["resolve"], now=NOW)
    assert (r.ok, r.status, r.code) == (False, 401, "body_mismatch")

    seen = memory_replay_store()
    assert check_a2a_message(msg, world["resolve"], now=NOW, seen=seen).ok
    assert check_a2a_message(msg, world["resolve"], now=NOW, seen=seen).code == "replay"

    assert check_a2a_message(msg, world["resolve"], now=NOW, audience="avow:other.example:agent:x").code == "audience_mismatch"

    r = check_a2a_message(USER_MESSAGE, world["resolve"], now=NOW)
    assert (r.ok, r.status, r.code) == (False, 401, "malformed")


def test_reads_core_0_2_location(world):
    msg = world["sign"](USER_MESSAGE)
    legacy = {**USER_MESSAGE, "metadata": {"avow": read_a2a_payload(msg)}}
    assert check_a2a_message(legacy, world["resolve"], now=NOW).ok
