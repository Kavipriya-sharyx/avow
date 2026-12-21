import logging

import numpy as np
from fastapi.testclient import TestClient

from app.main import create_app
from conftest import AUTH, make_settings
from synth import HIGH, LOW, FakeEmbedder, silence, voice, wav_bytes


def files(a: bytes, b: bytes) -> dict:
    return {"file_a": ("private-name-a.wav", a), "file_b": ("private-name-b.wav", b)}


def test_health_is_public(client):
    client.headers.pop("Authorization")
    body = client.get("/health").json()
    assert body["ok"] is True and body["model_loaded"] is True
    assert set(body) == {"ok", "version", "time", "model_loaded"}


def test_compare_same_and_different(client, uploads):
    same = client.post("/api/v1/compare", files=files(wav_bytes(voice(LOW, 4, seed=1)), wav_bytes(voice(LOW, 5, seed=2)))).json()
    other = client.post("/api/v1/compare", files=files(wav_bytes(voice(LOW, 4)), wav_bytes(voice(HIGH, 4)))).json()
    assert same["same_speaker"] is True and same["score"] > 0.9
    assert other["same_speaker"] is False and other["score"] < same["score"]
    assert same["threshold"] == 0.25
    assert list(uploads.iterdir()) == []  # nothing left behind


def test_compare_stereo_needs_a_channel(client, uploads):
    stereo = wav_bytes(np.stack([voice(LOW, 4), voice(HIGH, 4)], axis=1))
    mono = wav_bytes(voice(HIGH, 4))
    refused = client.post("/api/v1/compare", files=files(stereo, mono))
    assert refused.status_code == 422 and refused.json()["error"] == "channel_required"
    right = client.post("/api/v1/compare", files=files(stereo, mono), data={"channel_a": "1"}).json()
    left = client.post("/api/v1/compare", files=files(stereo, mono), data={"channel_a": "0"}).json()
    assert right["score"] > 0.9 > left["score"]
    assert list(uploads.iterdir()) == []


def test_compare_refuses_short_speech(client, uploads):
    mostly_silent = wav_bytes(np.concatenate([voice(LOW, 2), silence(10)]))
    res = client.post("/api/v1/compare", files=files(mostly_silent, wav_bytes(voice(LOW, 4))))
    assert res.status_code == 422 and res.json()["error"] == "insufficient_speech"
    assert list(uploads.iterdir()) == []


def test_embed(client):
    res = client.post("/api/v1/embed", files={"file": ("a.wav", wav_bytes(voice(LOW, 4)))})
    assert res.status_code == 200 and res.json()["dim"] == 192 and len(res.json()["embedding"]) == 192
    assert res.headers["cache-control"] == "no-store"


def test_errors(client):
    assert client.post("/api/v1/compare", files={"file_a": ("a.wav", b"x")}).json()["error"] == "bad_request"
    garbage = client.post("/api/v1/embed", files={"file": ("a.wav", b"not audio")})
    assert garbage.status_code == 422 and garbage.json()["error"] == "bad_audio"
    missing = client.get("/api/v1/nothing")
    assert missing.status_code == 404 and missing.json()["error"] == "not_found"


def test_size_limit(uploads):
    with TestClient(create_app(make_settings(uploads, max_request_mb=1), FakeEmbedder())) as c:
        res = c.post("/api/v1/embed", files={"file": ("a.wav", wav_bytes(voice(LOW, 40)))}, headers=AUTH)
        assert res.status_code == 413 and res.json()["error"] == "too_large"


def test_duration_limit(uploads):
    with TestClient(create_app(make_settings(uploads, max_audio_seconds=5), FakeEmbedder())) as c:
        res = c.post("/api/v1/embed", files={"file": ("a.wav", wav_bytes(voice(LOW, 6)))}, headers=AUTH)
        assert res.status_code == 413 and res.json()["error"] == "audio_too_long"


def test_auth(client):
    client.headers.pop("Authorization")
    body = files(wav_bytes(voice(LOW, 4)), wav_bytes(voice(LOW, 4)))
    for _ in range(5):
        res = client.post("/api/v1/compare", files=body, headers={"Authorization": "Bearer wrong"})
        assert res.status_code == 401 and res.json()["error"] == "unauthorized"
    assert client.post("/api/v1/compare", files=body, headers=AUTH).status_code == 429


def test_api_is_off_without_a_token(uploads):
    with TestClient(create_app(make_settings(uploads, token_sha256=""), FakeEmbedder())) as c:
        assert c.delete("/api/v1/data", headers=AUTH).status_code == 404
        assert c.get("/health").status_code == 200


def test_logs_hold_no_file_names(client, caplog):
    log = logging.getLogger("speaker")
    log.propagate = True
    try:
        with caplog.at_level(logging.INFO, logger="speaker"):
            client.post("/api/v1/compare", files=files(wav_bytes(voice(LOW, 4)), b"not audio"))
    finally:
        log.propagate = False
    assert "route=/api/v1/compare status=422" in caplog.text
    assert "private-name" not in caplog.text
