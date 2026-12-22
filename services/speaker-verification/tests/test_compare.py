import logging

import numpy as np
import pytest
from fastapi.testclient import TestClient

from conftest import AUTH_A, AUTH_B, AUTH_ADMIN, make_settings
from synth import HIGH, LOW, silence, voice, wav_bytes


@pytest.fixture
def form(mint):
    """Form fields and files for /compare: speakers staff_01 and staff_02 with valid consent."""

    def build(a: bytes, b: bytes, **extra):
        data = {"speaker_a": "staff_01", "speaker_b": "staff_02", "consent_a": mint("staff_01"), "consent_b": mint("staff_02")}
        data.update(extra)
        return {"files": {"file_a": ("private-name-a.wav", a), "file_b": ("private-name-b.wav", b)}, "data": data}

    return build


def test_health_is_public(client):
    client.headers.pop("Authorization")
    body = client.get("/health").json()
    assert body["ok"] is True and body["model_loaded"] is True
    assert set(body) == {"ok", "version", "time", "model_loaded"}


def test_compare_same_and_different(client, form):
    same = client.post("/api/v1/compare", **form(wav_bytes(voice(LOW, 4, seed=1)), wav_bytes(voice(LOW, 5, seed=2)))).json()
    other = client.post("/api/v1/compare", **form(wav_bytes(voice(LOW, 4)), wav_bytes(voice(HIGH, 4)))).json()
    assert same["same_speaker"] is True and same["score"] > 0.9
    assert other["same_speaker"] is False and other["score"] < same["score"]
    assert same["threshold"] == 0.25


def test_compare_stereo_needs_a_channel(client, form):
    stereo = wav_bytes(np.stack([voice(LOW, 4), voice(HIGH, 4)], axis=1))
    mono = wav_bytes(voice(HIGH, 4))
    refused = client.post("/api/v1/compare", **form(stereo, mono))
    assert refused.status_code == 422 and refused.json()["error"] == "channel_required"
    right = client.post("/api/v1/compare", **form(stereo, mono, channel_a="1")).json()
    left = client.post("/api/v1/compare", **form(stereo, mono, channel_a="0")).json()
    assert right["score"] > 0.9 > left["score"]


def test_compare_refuses_short_speech(client, form):
    mostly_silent = wav_bytes(np.concatenate([voice(LOW, 2), silence(10)]))
    res = client.post("/api/v1/compare", **form(mostly_silent, wav_bytes(voice(LOW, 4))))
    assert res.status_code == 422 and res.json()["error"] == "insufficient_speech"


def test_compare_needs_consent_for_both(client, form, mint):
    body = form(wav_bytes(voice(LOW, 4)), wav_bytes(voice(LOW, 4)), consent_b="")
    res = client.post("/api/v1/compare", **body)
    assert res.status_code == 403 and res.json()["error"] == "consent_required"


def test_embed_is_gone(client):
    assert client.post("/api/v1/embed", files={"file": ("a.wav", wav_bytes(voice(LOW, 4)))}).status_code == 404


def test_errors(client):
    assert client.post("/api/v1/compare", files={"file_a": ("a.wav", b"x")}).json()["error"] == "bad_request"
    missing = client.get("/api/v1/nothing")
    assert missing.status_code == 404 and missing.json()["error"] == "not_found"


def test_size_limit(make_app, form):
    with TestClient(make_app(max_request_mb=1)) as c:
        res = c.post("/api/v1/compare", headers=AUTH_A, **form(wav_bytes(voice(LOW, 40)), wav_bytes(voice(LOW, 4))))
        assert res.status_code == 413 and res.json()["error"] == "too_large"


def test_duration_limit(make_app, form):
    with TestClient(make_app(max_audio_seconds=5)) as c:
        res = c.post("/api/v1/compare", headers=AUTH_A, **form(wav_bytes(voice(LOW, 6)), wav_bytes(voice(LOW, 4))))
        assert res.status_code == 413 and res.json()["error"] == "audio_too_long"


def test_auth(client, form):
    client.headers.pop("Authorization")
    body = form(wav_bytes(voice(LOW, 4)), wav_bytes(voice(LOW, 4)))
    for _ in range(5):
        res = client.post("/api/v1/compare", headers={"Authorization": "Bearer wrong"}, **body)
        assert res.status_code == 401 and res.json()["error"] == "unauthorized"
    assert client.post("/api/v1/compare", headers=AUTH_A, **body).status_code == 429


def test_admin_cannot_process_audio_and_customer_cannot_shred(client, form):
    body = form(wav_bytes(voice(LOW, 4)), wav_bytes(voice(LOW, 4)))
    assert client.post("/api/v1/compare", headers=AUTH_ADMIN, **body).json()["error"] == "forbidden"
    assert client.delete("/api/v1/customers/cust_a").json()["error"] == "forbidden"


def test_api_is_off_without_any_token(customers, transit, db):
    from app.customers import Customers
    from app.main import create_app
    from synth import FakeEmbedder

    app = create_app(make_settings(admin_token_sha256=""), FakeEmbedder(), customers=Customers({}), transit=transit, store=db)
    with TestClient(app) as c:
        assert c.delete("/api/v1/data", headers=AUTH_A).status_code == 404
        assert c.get("/health").status_code == 200


def test_logs_hold_no_audio_or_file_names(client, form, caplog):
    audio_bytes = wav_bytes(voice(LOW, 4))
    log = logging.getLogger("speaker")
    log.propagate = True
    try:
        with caplog.at_level(logging.INFO, logger="speaker"):
            client.post("/api/v1/compare", **form(audio_bytes, b"not audio"))
    finally:
        log.propagate = False
    assert "route=/api/v1/compare status=422 customer=cust_a" in caplog.text
    assert "private-name" not in caplog.text
    assert audio_bytes[:48].hex() not in caplog.text and repr(audio_bytes[44:96]) not in caplog.text
