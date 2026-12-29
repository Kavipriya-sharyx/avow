"""Against a real Vault and a real Postgres (the docker-compose ones). Switched on with RUN_INTEGRATION=1.

Needs: VAULT_ADDR, VAULT_ROOT_TOKEN (to create keys), SPEAKER_VAULT_TOKEN, SPEAKER_VAULT_SHRED_TOKEN,
DATABASE_URL; optionally VAULT_ROLE_ID and VAULT_SECRET_ID. Synthetic audio only.
"""

import os
import secrets

import numpy as np
import pytest
from avow import public_jwk_of
from fastapi.testclient import TestClient

from app import crypto
from app.customers import Customers
from app.errors import ServiceError
from app.main import create_app
from app.store import PostgresStore
from app.vault import HvacTransit, key_name
from conftest import ISSUER, answer_challenge, make_settings, sha256
from fakes import FakeTranscriber, SingleSpeaker
from synth import LOW, FakeEmbedder, voice, wav_bytes

pytestmark = pytest.mark.skipif(os.environ.get("RUN_INTEGRATION") != "1", reason="set RUN_INTEGRATION=1 with Vault and Postgres running")
ENV = os.environ.get


def client_for(token):
    return HvacTransit(ENV("VAULT_ADDR"), token=token, timeout=5)


@pytest.fixture(scope="module")
def admin():
    return client_for(ENV("VAULT_ROOT_TOKEN"))


@pytest.fixture
def cust(admin):
    name = "it" + secrets.token_hex(3)
    admin.create_key(key_name(name))
    return name  # the tests delete their keys with the shred token; any leftover is a harmless dev key


def test_real_vault_round_trip_and_isolation(admin, cust):
    service, shred = client_for(ENV("SPEAKER_VAULT_TOKEN")), client_for(ENV("SPEAKER_VAULT_SHRED_TOKEN"))
    other = "it" + secrets.token_hex(3)
    admin.create_key(key_name(other))
    vec = np.random.default_rng(1).normal(size=192).astype("<f4")
    ctx = crypto.aad(cust, "r1", "j1", "rev")
    service.check(key_name(cust))
    sealed = crypto.seal(service, cust, ctx, vec)
    assert sealed.wrapped_key.startswith("vault:v1:")
    assert np.array_equal(crypto.open_(service, cust, ctx, sealed), vec)
    with pytest.raises(ServiceError) as e:                       # another customer's key cannot unwrap it
        crypto.open_(service, other, ctx, sealed)
    assert e.value.status == 403 and e.value.code == "decryption_failed"
    with pytest.raises(ServiceError) as e:                       # the everyday token cannot delete keys
        service.delete_key(key_name(cust))
    assert e.value.code == "vault_unavailable"
    assert shred.delete_key(key_name(cust)) is True              # crypto-shredding
    with pytest.raises(ServiceError) as e:
        crypto.open_(service, cust, ctx, sealed)
    assert e.value.code == "key_missing"
    shred.delete_key(key_name(other))


def test_rotation_and_rewrap(admin, cust):
    import hvac

    service = client_for(ENV("SPEAKER_VAULT_TOKEN"))
    sealed = crypto.seal(service, cust, b"ctx", np.ones(192, dtype="<f4"))
    hvac.Client(url=ENV("VAULT_ADDR"), token=ENV("VAULT_ROOT_TOKEN")).secrets.transit.rotate_key(name=key_name(cust))
    new = service.rewrap(key_name(cust), sealed.wrapped_key)
    assert new.startswith("vault:v2:") and new != sealed.wrapped_key
    assert np.array_equal(crypto.open_(service, cust, b"ctx", crypto.Sealed(sealed.ciphertext, sealed.nonce, new)), np.ones(192, dtype="<f4"))


def test_vault_unreachable_and_key_missing():
    with pytest.raises(ServiceError) as e:
        HvacTransit("http://127.0.0.1:9", token="x", timeout=1).check("customer-x")
    assert e.value.code == "vault_unavailable"
    with pytest.raises(ServiceError) as e:
        client_for(ENV("SPEAKER_VAULT_TOKEN")).check("customer-does-not-exist")
    assert e.value.code == "key_missing"


@pytest.mark.skipif(not ENV("VAULT_ROLE_ID"), reason="no AppRole configured")
def test_approle_login(cust):
    role = HvacTransit(ENV("VAULT_ADDR"), role_id=ENV("VAULT_ROLE_ID"), secret_id=ENV("VAULT_SECRET_ID"), timeout=5)
    role.check(key_name(cust))


def test_postgres_store_round_trip():
    from dataclasses import replace

    from app.store import VerificationRecord, VoiceprintRecord

    db = PostgresStore(ENV("DATABASE_URL"))
    db.init()
    cid = "it" + secrets.token_hex(3)
    rec = VoiceprintRecord("id" + cid, cid, "staff_01", "rev", b"\x00\x01cipher", b"nonce-12-by!", "vault:v1:xyz", key_name(cid), "sha256:a", 4.0, 3.5, 16000, "jti", "sha256:c", "jws", 123)
    db.put(rec)
    assert db.get(cid, "staff_01") == rec
    db.put(replace(rec, id="id2" + cid))                         # enrolling again replaces
    assert db.get(cid, "staff_01").id == "id2" + cid
    db.add_verification(VerificationRecord(cid, "id2" + cid, "staff_01", 0.9, 0.25, True, "sha256:b", 3.0, "jti", "rev", 124))
    assert len(db.verifications(cid, "staff_01")) == 1
    db.set_wrapped_key("id2" + cid, "vault:v2:new")
    assert db.wrapped_keys(cid) == [("id2" + cid, "vault:v2:new")]
    assert db.delete_customer(cid) == 2 and db.get(cid, "staff_01") is None
    with pytest.raises(ServiceError) as e:
        PostgresStore("postgresql://nobody:x@127.0.0.1:9/none").get("a", "b")
    assert e.value.code == "store_unavailable"


def answer_for(c, mint, cust, auth):
    res = c.post("/api/v1/challenge", headers=auth, data={"speaker_id": "staff_01", "consent": mint("staff_01", customer=cust)})
    assert res.status_code == 201, res.text
    c.asr.text = " ".join(res.json()["digits"])
    return res.json()["challenge_id"]


def test_postgres_challenges_are_single_use_and_limited():
    from concurrent.futures import ThreadPoolExecutor

    from app.store import ChallengeRecord

    db = PostgresStore(ENV("DATABASE_URL"))
    db.init()
    cid = "it" + secrets.token_hex(3)

    def add(i, speaker="staff_01", at=1000.0):
        try:
            db.add_challenge(ChallengeRecord(f"{cid}-{speaker}-{i}", cid, speaker, "0472", at, at + 60), 5, 600)
            return "ok"
        except ServiceError as e:
            return e.code

    def use(i, customer=cid, speaker="staff_01", at=1001.0):
        try:
            return db.use_challenge(f"{cid}-staff_01-{i}", customer, speaker, at)
        except ServiceError as e:
            return e.code

    with ThreadPoolExecutor(12) as pool:  # parallel requests cannot slip past the limit
        added = list(pool.map(add, range(12)))
    assert added.count("ok") == 5 and added.count("too_many_challenges") == 7
    stored = [i for i, r in enumerate(added) if r == "ok"]
    first, second = stored[0], stored[1]
    assert use(first, customer=cid + "x") == "challenge_not_found" and use(first, speaker="staff_02") == "challenge_not_found"
    with ThreadPoolExecutor(8) as pool:  # parallel attempts: exactly one gets the digits
        used = list(pool.map(lambda _: use(first), range(8)))
    assert sorted(used) == ["0472"] + ["challenge_used"] * 7
    assert use(second, at=1061.0) == "challenge_expired"
    assert add("later", at=1601.0) == "ok" and add("other", speaker="staff_02") == "ok"
    db.delete_customer(cid)
    assert use(stored[2]) == "challenge_not_found"


def test_whole_service_on_real_vault_and_postgres(admin, cust, issuer_key, mint):
    import psycopg

    token = "tok-" + secrets.token_hex(8)
    customers = Customers.from_dict({cust: {"token_sha256": sha256(token), "consent_issuers": {ISSUER: {"keys": [public_jwk_of(issuer_key["public_jwk"])]}}}})
    admin_token = "adm-" + secrets.token_hex(8)
    store = PostgresStore(ENV("DATABASE_URL"))
    store.init()
    app_asr = FakeTranscriber()
    app = create_app(make_settings(admin_token_sha256=sha256(admin_token)), FakeEmbedder(), diarizer=SingleSpeaker(), customers=customers,
                     transit=client_for(ENV("SPEAKER_VAULT_TOKEN")), store=store, shredder=client_for(ENV("SPEAKER_VAULT_SHRED_TOKEN")), transcriber=app_asr)
    auth, adm = {"Authorization": f"Bearer {token}"}, {"Authorization": f"Bearer {admin_token}"}
    data = wav_bytes(voice(LOW, 4, seed=1))
    with TestClient(app) as c:
        c.asr = app_asr
        res = c.post("/api/v1/enroll", headers=auth, files={"file": ("a.wav", data)}, data={"speaker_id": "staff_01", "consent": mint("staff_01", customer=cust)})
        assert res.status_code == 201, res.text
        ok = c.post("/api/v1/verify", headers=auth, files={"file": ("a.wav", wav_bytes(voice(LOW, 5, seed=4)))}, data={"speaker_id": "staff_01", "consent": mint("staff_01", customer=cust),
                "challenge_id": answer_for(c, mint, cust, auth)})
        assert ok.json()["same_speaker"] is True
        with psycopg.connect(ENV("DATABASE_URL")) as conn:        # what is really in the database
            row = conn.execute("SELECT * FROM voiceprints WHERE customer_id = %s", (cust,)).fetchone()
        plain = FakeEmbedder().embed(voice(LOW, 4, seed=1)).astype("<f4").tobytes()
        assert plain[:24] not in b"".join(bytes(v) if isinstance(v, (bytes, memoryview)) else str(v).encode() for v in row)
        assert c.delete(f"/api/v1/customers/{cust}", headers=adm).json()["key_deleted"] is True
        gone = c.post("/api/v1/verify", headers=auth, files={"file": ("a.wav", data)}, data={"speaker_id": "staff_01", "consent": mint("staff_01", customer=cust)})
        assert gone.status_code == 404
