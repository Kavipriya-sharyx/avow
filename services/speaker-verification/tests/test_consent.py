import time

import pytest
from avow import decode
from fastapi.testclient import TestClient

from app.customers import Customers
from app.main import create_app
from conftest import AUTH_A, AUTH_B, ISSUER, make_settings, sha256, TOKEN_A
from synth import LOW, FakeEmbedder, voice, wav_bytes

NOW = int(time.time())


def enroll(client, consent, speaker="staff_01", headers=None):
    return client.post(
        "/api/v1/enroll", headers=headers or {},
        files={"file": ("a.wav", wav_bytes(voice(LOW, 4)))}, data={"speaker_id": speaker, "consent": consent},
    )


CASES = [
    ("missing", lambda m: "", "consent_required"),
    ("garbage", lambda m: "not.a.receipt", "consent_invalid"),
    ("expired", lambda m: m("staff_01", iat=NOW - 1000, exp=NOW - 10), "consent_expired"),
    ("no expiry", lambda m: m("staff_01", exp=None), "consent_invalid"),
    ("lasts too long", lambda m: m("staff_01", exp=NOW + 400 * 86400), "consent_invalid"),
    ("another customer", lambda m: m("staff_01", customer="cust_b"), "consent_wrong_customer"),
    ("another speaker", lambda m: m("staff_02"), "consent_wrong_subject"),
    ("another purpose", lambda m: m("staff_01", purpose="marketing"), "consent_wrong_purpose"),
    ("not a consent", lambda m: m("staff_01", action="message.send"), "consent_invalid"),
    ("consent denied", lambda m: m("staff_01", outcome="denied"), "consent_invalid"),
    ("no detail", lambda m: m("staff_01", detail={}), "consent_wrong_purpose"),
    ("unknown issuer", lambda m: m("staff_01", signer="rogue"), "consent_untrusted_issuer"),
    ("trusted name, unknown key", lambda m: m("staff_01", signer="rogue", iss=ISSUER), "consent_untrusted_issuer"),
    ("tampered signature", lambda m: (lambda r: r[:-4] + ("AAAA" if not r.endswith("AAAA") else "BBBB"))(m("staff_01")), "consent_invalid"),
    ("tampered payload", lambda m: (lambda h, p, s: ".".join([h, p[:-2] + ("AA" if not p.endswith("AA") else "BB"), s]))(*m("staff_01").split(".")), "consent_invalid"),
]


@pytest.mark.parametrize("name,make,code", CASES, ids=[c[0] for c in CASES])
def test_bad_consent_is_403_and_nothing_happens(client, transit, db, mint, name, make, code):
    res = enroll(client, make(mint))
    assert res.status_code == 403, res.text
    assert res.json()["error"] == code and res.json()["detail"]
    assert db.records == {} and transit.calls == [] and transit.issued == []


def test_receipt_of_one_customer_is_refused_for_another(client, mint):
    res = enroll(client, mint("staff_01", customer="cust_a"), headers=AUTH_B)
    assert res.status_code == 403 and res.json()["error"] == "consent_wrong_customer"


def test_withdrawn_consent_is_refused(issuer_key, transit, db, mint):
    from avow import public_jwk_of

    receipt = mint("staff_01")
    jti = decode(receipt)["payload"]["jti"]
    customers = Customers.from_dict({"cust_a": {
        "token_sha256": sha256(TOKEN_A),
        "consent_issuers": {ISSUER: {"keys": [public_jwk_of(issuer_key["public_jwk"])]}},
        "revoked_consents": [jti],
    }})
    with TestClient(create_app(make_settings(), FakeEmbedder(), customers=customers, transit=transit, store=db)) as c:
        res = enroll(c, receipt, headers=AUTH_A)
    assert res.status_code == 403 and res.json()["error"] == "consent_revoked"
    assert db.records == {}


def test_valid_consent_is_accepted_and_saved_with_the_record(client, db, mint):
    receipt = mint("staff_01")
    assert enroll(client, receipt).status_code == 201
    record = db.get("cust_a", "staff_01")
    payload = decode(receipt)["payload"]
    assert record.consent_jti == payload["jti"] and record.consent_jws == receipt
    from avow import hash as avow_hash

    assert record.consent_sha256 == avow_hash(receipt)


# ---- A withdrawn consent is refused on every route, not only on enroll ---------------------------------------------------

class Spy(FakeEmbedder):
    """Counts how many times audio reached the model."""

    def __init__(self):
        self.calls = 0

    def embed(self, wav):
        self.calls += 1
        return super().embed(wav)


def app_with_withdrawn(issuer_key, transit, db, spy, *receipts):
    from avow import public_jwk_of

    customers = Customers.from_dict({"cust_a": {
        "token_sha256": sha256(TOKEN_A),
        "consent_issuers": {ISSUER: {"keys": [public_jwk_of(issuer_key["public_jwk"])]}},
        "revoked_consents": [decode(r)["payload"]["jti"] for r in receipts],
    }})
    return TestClient(create_app(make_settings(), spy, customers=customers, transit=transit, store=db))


def test_withdrawn_consent_is_refused_on_verify(client, issuer_key, transit, db, mint):
    receipt = mint("staff_01")
    assert enroll(client, receipt).status_code == 201
    calls_after_enrol, spy = list(transit.calls), Spy()
    with app_with_withdrawn(issuer_key, transit, db, spy, receipt) as c:
        res = c.post("/api/v1/verify", headers=AUTH_A, files={"file": ("a.wav", wav_bytes(voice(LOW, 4)))},
                     data={"speaker_id": "staff_01", "consent": receipt})
    assert res.status_code == 403 and res.json()["error"] == "consent_revoked" and res.json()["detail"]
    assert spy.calls == 0 and transit.calls == calls_after_enrol   # the audio was not used and Vault was not asked
    assert db.logs == []                                            # no verification was recorded


def test_withdrawn_consent_is_refused_on_compare(issuer_key, transit, db, mint):
    ok, withdrawn, spy = mint("staff_01"), mint("staff_02"), Spy()
    with app_with_withdrawn(issuer_key, transit, db, spy, withdrawn) as c:
        res = c.post("/api/v1/compare", headers=AUTH_A,
                     files={"file_a": ("a.wav", wav_bytes(voice(LOW, 4))), "file_b": ("b.wav", wav_bytes(voice(LOW, 4, seed=2)))},
                     data={"speaker_a": "staff_01", "speaker_b": "staff_02", "consent_a": ok, "consent_b": withdrawn})
    assert res.status_code == 403 and res.json()["error"] == "consent_revoked" and res.json()["detail"]
    assert spy.calls == 0


def test_withdrawn_consent_is_refused_on_batch_report(issuer_key, transit, db, mint):
    import json

    ok, withdrawn, spy = mint("staff_01"), mint("staff_02"), Spy()
    labels = "call_id,file_path,staff_id\nc1,c1.wav,staff_01\nc2,c2.wav,staff_02\n"
    with app_with_withdrawn(issuer_key, transit, db, spy, withdrawn) as c:
        res = c.post("/api/v1/batch-report", headers=AUTH_A, data={}, files=[
            ("labels", ("labels.csv", labels.encode())),
            ("consents", ("consents.json", json.dumps({"staff_01": ok, "staff_02": withdrawn}).encode())),
            ("files", ("c1.wav", wav_bytes(voice(LOW, 4)))), ("files", ("c2.wav", wav_bytes(voice(LOW, 4, seed=2)))),
        ])
        jobs = c.delete("/api/v1/data", headers=AUTH_A).json()["jobs_deleted"]
    assert res.status_code == 403 and res.json()["error"] == "consent_invalid"
    assert "staff_02: consent_revoked" in res.json()["detail"] and "staff_01" not in res.json()["detail"]
    assert spy.calls == 0 and jobs == 0                             # nothing was processed and no job was started
