import base64
import dataclasses
import logging

import numpy as np
import pytest

from app import audio, crypto
from app.errors import ServiceError
from app.vault import key_name
from conftest import AUTH_ADMIN, AUTH_B, answer_challenge
from synth import HIGH, LOW, FakeEmbedder, voice, wav_bytes


def enroll(client, mint, data=None, speaker="staff_01", headers=None, **extra):
    return client.post(
        "/api/v1/enroll", headers=headers or {}, files={"file": ("a.wav", data or wav_bytes(voice(LOW, 4, seed=1)))},
        data={"speaker_id": speaker, "consent": mint(speaker), **extra},
    )


def verify(client, mint, data, speaker="staff_01", headers=None):
    return client.post("/api/v1/verify", headers=headers or {}, files={"file": ("v.wav", data)},
                       data={"speaker_id": speaker, "consent": mint(speaker), "challenge_id": answer_challenge(client, mint, speaker, headers)})


def test_enroll_then_verify_without_any_stored_audio(client, mint, db):
    res = enroll(client, mint)
    assert res.status_code == 201 and res.json()["speaker_id"] == "staff_01"
    same = verify(client, mint, wav_bytes(voice(LOW, 5, seed=9))).json()
    other = verify(client, mint, wav_bytes(voice(HIGH, 5, seed=9))).json()
    assert same["same_speaker"] is True and same["score"] > 0.9 and same["advisory"] is True
    assert other["same_speaker"] is False and other["score"] < same["score"]
    assert len(db.logs) == 2 and not hasattr(db.logs[0], "audio")
    assert db.logs[0].audio_sha256.startswith("sha256:")


def test_the_stored_record_has_no_plaintext_embedding(client, mint, db):
    data = wav_bytes(voice(LOW, 4, seed=1))
    enroll(client, mint, data)
    record = db.get("cust_a", "staff_01")
    plain = FakeEmbedder().embed(audio.prepare(data).speech).astype("<f4").tobytes()
    blob = b"".join(v if isinstance(v, bytes) else str(v).encode() for v in dataclasses.asdict(record).values())
    for needle in (plain[:24], base64.b64encode(plain)[:32], plain.hex()[:48].encode(), str(float(np.frombuffer(plain, "<f4")[0])).encode()):
        assert needle not in blob
    assert not any("embed" in f.name and f.name != "ciphertext" for f in dataclasses.fields(record))
    assert not any(isinstance(v, (bytes, str)) and data[:44] in (v if isinstance(v, bytes) else v.encode()) for v in dataclasses.asdict(record).values())


def test_the_record_holds_only_the_allowed_facts(client, mint, db):
    enroll(client, mint)
    r = db.get("cust_a", "staff_01")
    assert r.vault_key == "customer-cust_a" and r.wrapped_key.startswith("vault:v1:")
    assert r.sample_rate == 16000 and r.audio_seconds == pytest.approx(4, abs=0.1) and r.speech_seconds == pytest.approx(4, abs=0.1)
    assert {f.name for f in dataclasses.fields(r)} == {
        "id", "customer_id", "speaker_ref", "model_revision", "ciphertext", "nonce", "wrapped_key", "vault_key", "audio_sha256",
        "audio_seconds", "speech_seconds", "sample_rate", "consent_jti", "consent_sha256", "consent_jws", "created_at"}


def test_verify_needs_an_enrolled_speaker_and_stays_inside_the_customer(client, mint, db):
    assert verify(client, mint, wav_bytes(voice(LOW, 4))).json()["error"] == "not_enrolled"
    enroll(client, mint)
    other = client.post("/api/v1/verify", headers=AUTH_B, files={"file": ("v.wav", wav_bytes(voice(LOW, 4)))},
                        data={"speaker_id": "staff_01", "consent": mint("staff_01", customer="cust_b")})
    assert other.status_code == 404 and other.json()["error"] == "not_enrolled"


def test_enrolling_again_replaces(client, mint, db):
    enroll(client, mint)
    first = db.get("cust_a", "staff_01").id
    enroll(client, mint, wav_bytes(voice(HIGH, 4)))
    assert len(db.records) == 1 and db.get("cust_a", "staff_01").id != first


def test_a_voiceprint_from_another_model_must_be_enrolled_again(client, mint, db):
    enroll(client, mint)
    db.records[("cust_a", "staff_01")] = dataclasses.replace(db.get("cust_a", "staff_01"), model_revision="old")
    res = verify(client, mint, wav_bytes(voice(LOW, 4)))
    assert res.status_code == 409 and res.json()["error"] == "model_changed"


# ---- Fail closed -----------------------------------------------------------------------------------------------------------
def test_enroll_with_vault_down_stores_nothing(client, mint, db, transit):
    transit.down = True
    res = enroll(client, mint)
    assert res.status_code == 503 and res.json()["error"] == "vault_unavailable" and res.json()["detail"]
    assert db.records == {} and transit.issued == []


def test_enroll_when_the_customer_key_is_missing_stores_nothing(client, mint, db, transit):
    del transit.keys[key_name("cust_a")]
    res = enroll(client, mint)
    assert res.status_code == 503 and res.json()["error"] == "key_missing"
    assert db.records == {}


def test_vault_dropping_out_mid_request_stores_nothing(client, mint, db, transit, monkeypatch):
    real = transit.datakey

    def flaky(key):
        transit.down = True  # Vault answers the first check, then disappears
        return real(key)

    monkeypatch.setattr(transit, "datakey", flaky)
    assert enroll(client, mint).status_code == 503
    assert db.records == {}


def test_verify_with_vault_down_fails_and_logs_nothing(client, mint, db, transit):
    enroll(client, mint)
    transit.down = True
    res = verify(client, mint, wav_bytes(voice(LOW, 4)))
    assert res.status_code == 503 and res.json()["error"] == "vault_unavailable"
    assert db.logs == []


def test_no_database_configured_fails_closed(customers, transit, mint):
    from fastapi.testclient import TestClient

    from app.main import create_app
    from conftest import AUTH_A, make_settings

    with TestClient(create_app(make_settings(), FakeEmbedder(), customers=customers, transit=transit)) as c:
        res = c.post("/api/v1/enroll", headers=AUTH_A, files={"file": ("a.wav", wav_bytes(voice(LOW, 4)))},
                     data={"speaker_id": "staff_01", "consent": mint("staff_01")})
    assert res.status_code == 503 and res.json()["error"] == "store_unavailable"
    assert transit.issued == []


def test_bad_audio_stores_nothing(client, mint, db):
    res = enroll(client, mint, b"not audio")
    assert res.status_code == 422 and res.json()["error"] == "bad_audio" and db.records == {}
    short = enroll(client, mint, wav_bytes(voice(LOW, 1)))
    assert short.json()["error"] == "insufficient_speech" and db.records == {}


# ---- Deleting -------------------------------------------------------------------------------------------------------------------
def test_delete_a_speaker(client, mint, db):
    enroll(client, mint)
    verify(client, mint, wav_bytes(voice(LOW, 4)))
    assert client.delete("/api/v1/speakers/staff_01").json()["records_deleted"] == 2
    assert db.records == {} and db.logs == []
    assert verify(client, mint, wav_bytes(voice(LOW, 4))).json()["error"] == "not_enrolled"


def test_shredding_a_customer_makes_stored_voiceprints_unreadable_forever(client, mint, db, transit):
    enroll(client, mint)
    enroll(client, mint, speaker="staff_02")
    backup = db.get("cust_a", "staff_01")  # as if a database backup had kept it
    res = client.delete("/api/v1/customers/cust_a", headers=AUTH_ADMIN)
    assert res.json() == {"ok": True, "key_deleted": True, "records_deleted": 2}
    assert db.records == {}
    with pytest.raises(ServiceError) as e:
        crypto.open_(transit, "cust_a", crypto.aad("cust_a", backup.id, backup.consent_jti, backup.model_revision),
                     crypto.Sealed(backup.ciphertext, backup.nonce, backup.wrapped_key))
    assert e.value.code == "key_missing"
    assert "customer-cust_b" in transit.keys  # other customers are untouched


def test_shredding_with_vault_down_keeps_the_rows_for_a_retry(client, mint, db, transit):
    enroll(client, mint)
    transit.down = True
    assert client.delete("/api/v1/customers/cust_a", headers=AUTH_ADMIN).status_code == 503
    assert len(db.records) == 1


# ---- Logs -----------------------------------------------------------------------------------------------------------------------
def test_logs_hold_no_audio_embedding_or_consent(client, mint, caplog):
    data = wav_bytes(voice(LOW, 4, seed=1))
    receipt = mint("staff_01")
    log = logging.getLogger("speaker")
    log.propagate = True
    try:
        with caplog.at_level(logging.DEBUG):
            client.post("/api/v1/enroll", files={"file": ("secret-name.wav", data)}, data={"speaker_id": "staff_01", "consent": receipt})
            client.post("/api/v1/verify", files={"file": ("secret-name.wav", data)},
                        data={"speaker_id": "staff_01", "consent": receipt, "challenge_id": answer_challenge(client, mint)})
    finally:
        log.propagate = False
    text = caplog.text
    assert "route=/api/v1/enroll status=201 customer=cust_a" in text
    for needle in (data[:60].hex(), base64.b64encode(data[:60]).decode(), repr(data[44:100]), "secret-name", receipt, "embedding"):
        assert needle not in text


def test_shredding_needs_its_own_vault_credential(customers, transit, db, mint):
    from fastapi.testclient import TestClient

    from app.main import create_app
    from conftest import make_settings

    with TestClient(create_app(make_settings(), FakeEmbedder(), customers=customers, transit=transit, store=db)) as c:
        res = c.delete("/api/v1/customers/cust_a", headers=AUTH_ADMIN)
    assert res.status_code == 503 and res.json()["error"] == "shred_not_configured"
    assert "customer-cust_a" in transit.keys


def test_key_rotation_rewraps_without_breaking_verification(client, mint, db, transit):
    from app.rewrap import rewrap_customer

    enroll(client, mint)
    before = db.get("cust_a", "staff_01").wrapped_key
    assert rewrap_customer(transit, db, "cust_a") == 1
    assert db.get("cust_a", "staff_01").wrapped_key != before
    assert verify(client, mint, wav_bytes(voice(LOW, 4, seed=3))).json()["same_speaker"] is True


def test_a_voiceprint_locked_by_another_customers_key_is_a_403_with_error_and_detail(client, mint, db, transit):
    assert enroll(client, mint).status_code == 201
    record = db.get("cust_a", "staff_01")
    foreign = transit.datakey(key_name("cust_b")).wrapped         # a data key that only cust_b's Vault key can unwrap
    db.put(dataclasses.replace(record, wrapped_key=foreign))
    res = verify(client, mint, wav_bytes(voice(LOW, 5, seed=9)))
    assert res.status_code == 403
    assert res.json()["error"] == "decryption_failed" and res.json()["detail"]
    assert db.logs == []                                           # no verification was logged
