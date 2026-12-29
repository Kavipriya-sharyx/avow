"""Unit tests for behaviour the conformance vectors do not cover."""
from __future__ import annotations

import json

import pytest

import avow
from avow import (
    DEFAULT_ENVELOPE_TTL_SECONDS,
    DEFAULT_INTENT_TTL_SECONDS,
    HEADER,
    VERSION,
    AvowError,
    Signer,
    assert_grant_chain,
    avow_headers,
    calling_code_countries,
    canonical_json,
    card_key_resolver,
    chain_resolvers,
    check_action,
    check_tool,
    contact_allowed,
    create_card,
    create_envelope,
    create_grant,
    create_intent,
    create_receipt,
    decode,
    find_key,
    generate_key_pair,
    hash,
    hash_ref,
    is_avow_id,
    is_hash,
    is_valid_scope,
    limits_widening,
    memory_replay_store,
    merge_limits,
    parse_avow_id,
    format_avow_id,
    public_jwk_of,
    read_avow_headers,
    scope_covers,
    scopes_not_covered,
    static_resolver,
    status_for,
    thumbprint,
    tool_description_hash,
    try_verify,
    verify,
    verify_grant_chain,
    verify_http_request,
    verify_receipt_chain,
    well_known_resolver,
    well_known_revocations,
    within_hours,
)
from avow.encoding import base64url

NOW = 1796113800  # 2026-12-01 14:00 in Asia/Kolkata
IDS = {
    "operator": "avow:ops.example:org:ops",
    "principal": "avow:clinic.example:org:clinic",
    "agent": "avow:ops.example:agent:mira",
    "helper": "avow:ops.example:agent:helper",
}


def make_signer(iss):
    k = generate_key_pair()
    return {"private_jwk": k["private_jwk"], "public_jwk": k["public_jwk"], "kid": k["kid"], "iss": iss}


@pytest.fixture()
def world():
    operator, principal = make_signer(IDS["operator"]), make_signer(IDS["principal"])
    agent, helper = make_signer(IDS["agent"]), make_signer(IDS["helper"])
    domains = static_resolver({"ops.example": [operator["public_jwk"]], "clinic.example": [principal["public_jwk"]]})

    def card_for(sub, key, **extra):
        return create_card(
            {
                "iat": NOW - 86400, "sub": sub, "kind": "agent", "name": sub.split(":")[-1],
                "operator": {"id": IDS["operator"], "name": "Ops"}, "principal": {"id": IDS["principal"]},
                "ai": True, "channels": [{"type": "voice"}, {"type": "whatsapp"}, {"type": "https"}],
                "purposes": ["appointment", "sales_followup", "support"],
                "max_scopes": ["message.send", "booking.*", "agent.delegate", "payment.initiate"],
                "keys": {"keys": [key]}, **extra,
            },
            operator,
        )

    card = card_for(IDS["agent"], agent["public_jwk"])
    helper_card = card_for(IDS["helper"], helper["public_jwk"])
    root = create_grant(
        {"iat": NOW - 86400, "exp": NOW + 86400, "sub": IDS["agent"],
         "scopes": ["message.send", "booking.*", "agent.delegate"],
         "limits": {"hours": {"tz": "Asia/Kolkata", "from": "09:00", "to": "21:00"}, "countries": ["IN"],
                    "max_amount": {"value": 500, "currency": "INR"}},
         "confirm": ["booking.create"]},
        principal,
    )
    card_payload = verify(card, domains, now=NOW)["payload"]
    helper_payload = verify(helper_card, domains, now=NOW)["payload"]
    keys = card_key_resolver([card_payload, helper_payload], domains)
    return dict(operator=operator, principal=principal, agent=agent, helper=helper, domains=domains, card=card,
                helper_card=helper_card, root=root, keys=keys, card_payload=card_payload)


def request(w, body="hello", action="message.send", grants=None, intent_extra=None, env_extra=None, signer=None):
    signer = signer or w["agent"]
    grants = grants or [w["root"]]
    intent = create_intent(
        {"iat": NOW - 10, "to": {"type": "tel", "value": "+919876543210"}, "purpose": "appointment",
         "channel": "voice", **(intent_extra or {})},
        signer,
    )
    env = create_envelope(
        {"to": {"type": "tel", "value": "+919876543210"}, "intent": intent, "grant": grants[0], "action": action,
         "body": body, "iat": NOW - 5, **(env_extra or {})},
        signer,
    )
    return intent, env, grants


# ------------------------------------------------------------------ keys, ids, hash


def test_keys_and_thumbprint():
    k = generate_key_pair()
    assert k["kid"] == thumbprint(k["public_jwk"])
    assert "d" in k["private_jwk"] and "d" not in k["public_jwk"]
    assert public_jwk_of(k["private_jwk"]) == k["public_jwk"]
    assert find_key({"keys": [k["public_jwk"]]}, k["kid"]) == k["public_jwk"]
    no_kid = {kk: v for kk, v in k["public_jwk"].items() if kk != "kid"}
    assert find_key({"keys": [no_kid]}, k["kid"])["x"] == no_kid["x"]
    assert find_key(None, k["kid"]) is None
    # RFC 8037 appendix A.3 thumbprint
    assert thumbprint({"kty": "OKP", "crv": "Ed25519", "x": "11qYAYKxCrfVS_7TyWQHOg7hcvPapiMlrwIaaPcHURo"}) == (
        "kPrK_qmxVWaYVA9wwBF6Iuo3vVzz7TxHCTwXBygrS4k"
    )


def test_ids():
    assert parse_avow_id("avow:voiceops.example:agent:mira") == {"domain": "voiceops.example", "kind": "agent", "name": "mira"}
    for bad in ["avow:VoiceOps.example:agent:a", "avow:voiceops.example:robot:a", "avow:voiceops.example:agent:-a",
                "voiceops.example:agent:a", "avow:voiceops.example:agent:" + "a" * 64, "avow:localhost:3000:agent:a",
                42, "avow:x.example:agent:a\n"]:
        assert parse_avow_id(bad) is None, bad
    assert format_avow_id(parse_avow_id(IDS["agent"])) == IDS["agent"]


def test_hash():
    assert hash("") == "sha256:47DEQpj8HBSa-_TImW-5JCeuQeRkm5NMpJWZG3hSuFU"
    assert hash("abc") == hash(b"abc")
    assert is_hash(hash("x")) and not is_hash("sha256:abc") and not is_hash(hash("x") + "\n")
    assert hash_ref(hash("x")) == hash("x") and hash_ref("x") == hash("x")


# ------------------------------------------------------------------ signing defaults


def test_create_defaults(world):
    w = world
    card = verify(w["card"], w["domains"], now=NOW)
    assert card["header"] == {"alg": "EdDSA", "typ": "avow-card+jwt", "kid": w["operator"]["kid"], "iss": IDS["operator"]}
    assert card["payload"]["v"] == VERSION and isinstance(card["payload"]["jti"], str)
    # operator defaults to the signer
    minimal = create_card({"iat": NOW, "sub": IDS["agent"], "kind": "agent", "name": "m", "ai": True,
                           "purposes": ["support"], "max_scopes": ["message.send"]}, w["operator"])
    assert decode(minimal)["payload"]["operator"] == {"id": IDS["operator"]}
    intent, env, grants = request(w)
    ip = decode(intent)["payload"]
    assert ip["exp"] == ip["iat"] + DEFAULT_INTENT_TTL_SECONDS
    ep = decode(env)["payload"]
    assert ep["exp"] == NOW - 5 + DEFAULT_ENVELOPE_TTL_SECONDS
    assert ep["intent"] == hash(intent) and ep["grant"] == hash(w["root"]) and ep["body_hash"] == hash("hello")
    assert len(ep["nonce"]) == 22 and list(ep)[:4] == ["v", "iss", "iat", "exp"]
    empty = create_envelope({"to": {"type": "tel", "value": "+15550100"}, "intent": intent, "grant": w["root"],
                             "action": "message.send", "ttl_seconds": 60, "iat": NOW}, w["agent"])
    assert decode(empty)["payload"]["body_hash"] == hash("") and decode(empty)["payload"]["exp"] == NOW + 60
    with pytest.raises(AvowError) as e:
        create_envelope({"to": {"type": "tel", "value": "+1"}, "intent": intent, "grant": w["root"],
                         "action": "message.send", "ttl_seconds": 0}, w["agent"])
    assert e.value.code == "invalid_payload"


def test_signer_dataclass_and_errors(world):
    a = world["agent"]
    s = Signer(private_jwk=a["private_jwk"], kid=a["kid"], iss=a["iss"])
    jws = create_receipt({"iat": NOW, "action": "message.send", "outcome": "done"}, s)
    assert verify(jws, world["keys"], now=NOW)["payload"]["seq"] == 1
    with pytest.raises(AvowError) as e:
        create_receipt({"iss": IDS["helper"], "iat": NOW, "action": "x.y", "outcome": "done"}, s)
    assert e.value.code == "iss_mismatch"
    with pytest.raises(AvowError) as e:
        create_grant({"iat": NOW, "sub": IDS["agent"], "scopes": ["message.send"]}, world["principal"])
    assert e.value.code == "missing_exp"
    with pytest.raises(AvowError) as e:
        create_intent({"to": {"type": "tel", "value": "+1555"}, "purpose": "spam"}, s)
    assert e.value.code == "invalid_payload" and "purpose" in e.value.message
    with pytest.raises(AvowError) as e:
        create_card({"sub": "avow:other.example:agent:x", "kind": "agent", "name": "x", "ai": True,
                     "purposes": ["support"], "max_scopes": ["message.send"]}, world["operator"])
    assert e.value.code == "invalid_payload"


def test_receipt_chaining(world):
    a = world["agent"]
    r = []
    for i in range(3):
        r.append(create_receipt({"iat": NOW, "action": "message.send", "outcome": "done", "envelope": "x"}, a, r[-1] if r else None))
    payloads = [decode(x)["payload"] for x in r]
    assert [p["seq"] for p in payloads] == [1, 2, 3]
    assert "prev" not in payloads[0] and payloads[1]["prev"] == hash(r[0]) and payloads[2]["prev"] == hash(r[1])
    assert all(p["log"] == IDS["agent"] for p in payloads) and payloads[0]["envelope"] == hash("x")
    res = verify_receipt_chain(r, world["keys"], now=NOW)
    assert res.ok and res.head == hash(r[2])
    swapped = create_receipt({"iat": NOW, "action": "message.send", "outcome": "denied"}, a, r[0])
    res = verify_receipt_chain([r[0], swapped, r[2]], world["keys"], now=NOW)
    assert (res.ok, res.broken_at, res.code) == (False, 2, "prev_mismatch")
    res = verify_receipt_chain([r[0], r[2]], world["keys"], now=NOW)
    assert (res.broken_at, res.code) == (1, "seq_gap")
    assert verify_receipt_chain([], world["keys"]).code == "chain_empty"
    other = create_receipt({"iat": NOW, "log": IDS["helper"], "action": "x.y", "outcome": "done"}, a)
    with pytest.raises(AvowError) as e:
        create_receipt({"iat": NOW, "log": IDS["helper"], "action": "x.y", "outcome": "done"}, a, r[0])
    assert e.value.code == "log_mismatch"
    assert decode(other)["payload"]["log"] == IDS["helper"]


# ------------------------------------------------------------------ verify


def test_verify_failures(world):
    w = world
    good = w["root"]
    h, body, sig = good.split(".")
    assert verify(good, w["domains"], now=NOW, expect_typ="avow-grant+jwt")
    assert try_verify(good, w["domains"], now=NOW, expect_typ="avow-intent+jwt")["code"] == "bad_typ"
    assert try_verify(good, w["domains"], now=NOW + 86400)["code"] == "expired"
    assert try_verify(good, w["domains"], now=NOW - 90000)["code"] == "iat_in_future"
    assert try_verify("a.b", w["domains"])["code"] == "malformed"
    assert try_verify(good, lambda i, k: None, now=NOW)["code"] == "unknown_key"

    def boom(i, k):
        raise OSError("network down")

    assert try_verify(good, boom, now=NOW)["code"] == "key_fetch_failed"
    hdr = json.loads(avow.encoding.from_base64url(h))
    for change, code in [({"alg": "HS256"}, "bad_alg"), ({"typ": "JWT"}, "bad_typ"), ({"kid": None}, "missing_kid")]:
        forged = base64url(json.dumps({**hdr, **change}).encode()) + "." + body + "." + sig
        assert try_verify(forged, w["domains"], now=NOW)["code"] == code
    payload = json.loads(avow.encoding.from_base64url(body))
    payload["scopes"].append("payment.initiate")
    tampered = h + "." + base64url(json.dumps(payload).encode()) + "." + sig
    assert try_verify(tampered, w["domains"], now=NOW)["code"] == "bad_signature"
    other = make_signer(IDS["principal"])
    forged = create_grant({"iat": NOW, "exp": NOW + 10, "sub": IDS["agent"], "scopes": ["message.send"]},
                          {**other, "kid": w["principal"]["kid"]})
    assert try_verify(forged, w["domains"], now=NOW)["code"] == "bad_signature"
    jti = decode(good)["payload"]["jti"]
    assert try_verify(good, w["domains"], now=NOW, is_revoked=lambda i, j: j == jti)["code"] == "revoked"


def test_key_rotation():
    old, new = make_signer(IDS["principal"]), make_signer(IDS["principal"])
    r = static_resolver({"clinic.example": {"keys": [old["public_jwk"], new["public_jwk"]]}})
    for s in (old, new):
        g = create_grant({"iat": NOW, "exp": NOW + 10, "sub": IDS["agent"], "scopes": ["message.send"]}, s)
        assert verify(g, r, now=NOW)["header"]["kid"] == s["kid"]
    assert chain_resolvers(lambda i, k: None, r)(IDS["principal"], new["kid"])["x"] == new["public_jwk"]["x"]


# ------------------------------------------------------------------ scopes, limits, tools


def test_scopes():
    for s in ["message.send", "data.read:patients", "booking.*", "agent.delegate"]:
        assert is_valid_scope(s)
    for s in ["message", "Message.send", "*", "booking.*.x", "data.read:", "message.send\n"]:
        assert not is_valid_scope(s)
    assert scope_covers("booking.*", "booking.request.urgent")
    assert scope_covers("data.*", "data.read:patients")
    assert scope_covers("data.read", "data.read:patients")
    assert not scope_covers("data.read:patients", "data.read")
    assert not scope_covers("booking.request", "booking.*")
    assert not scope_covers("booking.*", "bookingx.request")
    assert scopes_not_covered(["a.b", "c.d"], ["a.*"]) == ["c.d"]


def test_hours_and_limits():
    day = {"tz": "Asia/Kolkata", "from": "09:00", "to": "21:00"}
    assert within_hours(NOW, day) and not within_hours(NOW + 7 * 3600, day) and within_hours(NOW - 5 * 3600, day)
    night = {"tz": "Asia/Kolkata", "from": "22:00", "to": "06:00"}
    assert not within_hours(NOW, night) and within_hours(NOW + 10 * 3600, night)
    assert limits_widening({"hours": {"tz": "Asia/Kolkata", "from": "23:00", "to": "01:00"}}, {"hours": night}) is None
    assert "outside" in limits_widening({"hours": {"tz": "Asia/Kolkata", "from": "05:00", "to": "07:00"}}, {"hours": night})
    assert limits_widening({}, {"channels": ["voice"]}) is None
    assert limits_widening({"channels": ["voice"]}, {"channels": None}) is None
    assert limits_widening({"channels": None}, {"channels": ["voice"]})
    assert "cannot be compared" in limits_widening({"mandate_ref": "b"}, {"mandate_ref": "a"})
    assert merge_limits({"a": 1, "b": 2}, {"b": None, "c": 3}) == {"a": 1, "b": 2, "c": 3}
    assert contact_allowed([NOW - 100], {"count": 2, "days": 7}, NOW)
    assert not contact_allowed([NOW - 100, NOW - 200], {"count": 2, "days": 7}, NOW)
    assert contact_allowed([NOW - 8 * 86400] * 5, {"count": 1, "days": 7}, NOW)
    assert contact_allowed([NOW], None, NOW)


def test_countries():
    assert calling_code_countries("+91 00000 00000") == ["IN"]
    assert calling_code_countries("+18765550123") == ["JM"]
    assert calling_code_countries("+12125550123") == ["US", "CA"]
    assert calling_code_countries("+77011234567") == ["KZ"]
    assert calling_code_countries("7700900123") is None


def test_canonical_json_and_tools():
    assert canonical_json({"b": 1, "a": [True, None, 1.0, 1e21]}) == '{"a":[true,null,1,1e+21],"b":1}'
    for bad in [float("nan"), float("inf"), {1: "x"}, "\ud800", object()]:
        with pytest.raises(TypeError):
            canonical_json(bad)
    t = {"name": "lookup", "description": "d", "inputSchema": {"b": 1, "a": 2}}
    assert tool_description_hash(t) == tool_description_hash({"inputSchema": {"a": 2, "b": 1}, "description": "d", "name": "lookup", "x": 1})
    assert tool_description_hash({"name": "n"}) == hash('{"description":"","inputSchema":{},"name":"n"}')
    card = {"tools": [{"name": "lookup", "description_hash": tool_description_hash(t), "server": "https://a.example"}]}
    assert check_tool(card, t, server="https://a.example").ok
    assert check_tool(card, t, server="https://b.example").code == "tool_not_listed"
    assert check_tool(card, {**t, "description": "poisoned"}).code == "tool_mismatch"
    assert check_tool(card, {"name": ""}).code == "tool_mismatch"


# ------------------------------------------------------------------ grants and check_action


def test_delegation_and_effective(world):
    w = world
    child = create_grant({"iat": NOW, "exp": NOW + 3600, "sub": IDS["helper"], "scopes": ["booking.request"],
                          "parent": w["root"], "limits": {"countries": ["IN"]}}, w["agent"])
    hc = verify(w["helper_card"], w["domains"], now=NOW)["payload"]
    eff = assert_grant_chain([child, w["root"]], w["keys"], now=NOW, card=hc)
    assert eff["exp"] == NOW + 3600 and eff["confirm"] == ["booking.create"]
    assert eff["limits"]["max_amount"] == {"value": 500, "currency": "INR"}
    assert verify_grant_chain([child], w["keys"], now=NOW).code == "chain_incomplete"
    assert verify_grant_chain([], w["keys"]).code == "chain_empty"
    wide = create_grant({"iat": NOW, "exp": NOW + 3600, "sub": IDS["helper"], "scopes": ["payment.initiate"],
                         "parent": w["root"]}, w["agent"])
    assert verify_grant_chain([wide, w["root"]], w["keys"], now=NOW).code == "scope_widened"
    assert verify_grant_chain([w["root"]], w["keys"], now=NOW, trusted_roots=["avow:x.example:org:x"]).code == "untrusted_root"


def test_check_action(world):
    w = world
    seen = memory_replay_store()
    intent, env, grants = request(w, intent_extra={"ref": "r1"})
    ok = check_action(env, intent, grants, w["card"], w["domains"], body="hello", now=NOW, seen=seen)
    assert ok.ok and ok.status == 200 and ok.needs_confirmation is False and ok.grant["limits"]["countries"] == ["IN"]
    again = check_action(env, intent, grants, w["card"], w["domains"], body="hello", now=NOW, seen=seen)
    assert (again.status, again.code) == (401, "replay")
    # another envelope under the same intent is fine; a different intent with the same ref is a duplicate
    env2 = create_envelope({"to": {"type": "tel", "value": "+919876543210"}, "intent": intent, "grant": grants[0],
                            "action": "message.send", "body": b"hello", "iat": NOW}, w["agent"])
    assert check_action(env2, intent, grants, w["card"], w["domains"], body=b"hello", now=NOW, seen=seen).ok
    i3, e3, _ = request(w, intent_extra={"ref": "r1", "iat": NOW - 1})
    assert check_action(e3, i3, grants, w["card"], w["domains"], body="hello", now=NOW, seen=seen).status == 409
    # rejected requests do not use up the jti
    i4, e4, _ = request(w)
    assert check_action(e4, i4, grants, w["card"], w["domains"], body="bye", now=NOW, seen=seen).code == "body_mismatch"
    assert check_action(e4, i4, grants, w["card"], w["domains"], body="hello", now=NOW, seen=seen).ok
    # permissions
    i, e, g = request(w, action="booking.create")
    r = check_action(e, i, g, w["card"], w["domains"], body="hello", now=NOW)
    assert r.ok and r.needs_confirmation is True
    i, e, g = request(w, action="payment.initiate")
    assert check_action(e, i, g, w["card"], w["domains"], body="hello", now=NOW).code == "scope_denied"
    i, e, g = request(w, intent_extra={"channel": "email"})
    assert check_action(e, i, g, w["card"], w["domains"], body="hello", now=NOW).code == "channel_not_allowed"
    assert check_action(e, i, g, w["card"], w["domains"], body="hello", now=NOW + 8 * 3600).code in ("expired", "outside_hours")
    i, e, g = request(w)
    late = check_action(e, i, g, w["card"], w["domains"], body="hello", now=NOW + 200)
    assert late.ok
    i, e, g = request(w, intent_extra={"to": {"type": "tel", "value": "+447700900123"}})
    r = check_action(e, i, g, w["card"], w["domains"], body="hello", now=NOW)
    assert (r.status, r.code) == (403, "country_not_allowed")
    assert check_action(e, i, g, w["card"], w["domains"], body="hello", now=NOW, country="IN").ok
    i, e, g = request(w)
    assert check_action(e, i, g, w["card"], w["domains"], body="hello", now=NOW,
                        amount={"value": 600, "currency": "INR"}).code == "amount_exceeded"
    assert check_action(e, i, g, w["card"], w["domains"], body="hello", now=NOW,
                        audience="avow:x.example:agent:y").code == "audience_mismatch"
    assert check_action(e, i, g, w["card"], w["domains"], body="hello", now=NOW,
                        audience={"type": "tel", "value": "+919876543210"}).ok
    for garbage in [None, 42, "x.y.z", ""]:
        r = check_action(garbage, garbage, [garbage], garbage, w["domains"], body=None, now=NOW)
        assert not r.ok and r.status == 401
    assert status_for("duplicate_intent") == 409 and status_for("scope_denied") == 403 and status_for("replay") == 401


# ------------------------------------------------------------------ http and resolvers


def test_http(world):
    w = world
    intent, env, grants = request(w)
    headers = avow_headers(env, intent, grants)
    assert headers[HEADER["grant"]] == grants[0]
    lower = {k.lower(): v for k, v in headers.items()}
    assert read_avow_headers(lower) == {"envelope": env, "intent": intent, "grants": grants}
    r = verify_http_request(lower, w["domains"], body=b"hello", card=w["card"], now=NOW)
    assert r.ok, r.reason
    r = verify_http_request({}, w["domains"])
    assert (r.status, r.code) == (401, "missing_header")
    r = verify_http_request(lower, w["domains"], body=b"hello", now=NOW, resolve_card=lambda agent_id: w["card"])
    assert r.ok
    r = verify_http_request(lower, w["domains"], body=b"hello", now=NOW, resolve_card=lambda agent_id: None)
    assert r.code == "unknown_key"


def test_well_known_resolver(world):
    w = world
    calls = []
    files = {
        "https://ops.example/.well-known/avow/jwks.json": json.dumps({"keys": [w["operator"]["public_jwk"]]}).encode(),
        "https://clinic.example/.well-known/avow/jwks.json": json.dumps({"keys": [w["principal"]["public_jwk"]]}).encode(),
        "https://ops.example/.well-known/avow/agents/mira.jwt": w["card"].encode() + b"\n",
        "https://clinic.example/.well-known/avow/revoked.json": json.dumps({"revoked": [{"jti": "gone"}]}).encode(),
    }

    def fetch(url, headers):
        calls.append(url)
        return (200, files[url]) if url in files else (404, b"")

    resolve = well_known_resolver(fetch)
    assert resolve(IDS["principal"], w["principal"]["kid"])["x"] == w["principal"]["public_jwk"]["x"]
    assert resolve(IDS["agent"], w["agent"]["kid"])["x"] == w["agent"]["public_jwk"]["x"]  # via the agent card
    n = len(calls)
    resolve(IDS["principal"], w["principal"]["kid"])
    assert len(calls) == n  # cached
    i, e, g = request(w)
    assert check_action(e, i, g, w["card"], resolve, body="hello", now=NOW).ok
    revoked = well_known_revocations(fetch)
    assert revoked(IDS["principal"], "gone") and not revoked(IDS["principal"], "other")
    assert not revoked(IDS["operator"], "gone")  # 404 means nothing revoked

    def down(url, headers):
        raise OSError("unreachable")

    with pytest.raises(AvowError) as err:
        well_known_resolver(down)(IDS["principal"], "k")
    assert err.value.code == "key_fetch_failed"
    assert well_known_resolver(lambda u, h: (500, b""), agent_cards=False)("bad id", "k") is None


def test_resolvers_refuse_non_public_hosts():
    seen = []

    def spy(url, headers):
        seen.append(url)
        return 200, b'{"keys": [], "revoked": []}'

    for id in ("avow:169.254.169.254:org:x", "avow:localhost:org:x", "avow:db.internal:org:x", "avow:0x7f.1:org:x"):
        for call in (lambda: well_known_resolver(spy)(id, "k"), lambda: avow.well_known_card_resolver(spy)(id),
                     lambda: avow.well_known_revocations(spy)(id, "j")):
            with pytest.raises(AvowError) as err:
                call()
            assert err.value.code == "key_fetch_failed"
    assert seen == []
    assert avow.is_fetchable_domain("voiceops.example")
    # Local development keeps working through an explicit URL override (§3.1).
    well_known_resolver(spy, url_for=lambda d: "http://localhost:8080/jwks.json", agent_cards=False)("avow:localhost:org:x", "k")
    assert seen == ["http://localhost:8080/jwks.json"]
