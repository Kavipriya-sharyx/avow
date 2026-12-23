"""POST /api/v1/verify: match, no match, no enrolment, and where the threshold falls."""

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from conftest import AUTH_A, answer_challenge
from synth import HIGH, LOW, voice, wav_bytes

SPEAKER = "staff_01"


def enroll(client, mint, pitch=LOW):
    res = client.post("/api/v1/enroll", files={"file": ("a.wav", wav_bytes(voice(pitch, 4, seed=1)))},
                      data={"speaker_id": SPEAKER, "consent": mint(SPEAKER)})
    assert res.status_code == 201


def verify(client, mint, pitch=LOW):
    return client.post("/api/v1/verify", files={"file": ("v.wav", wav_bytes(voice(pitch, 5, seed=9)))},
                       data={"speaker_id": SPEAKER, "consent": mint(SPEAKER), "challenge_id": answer_challenge(client, mint, SPEAKER)})


def test_match(client, mint, db):
    enroll(client, mint)
    res = verify(client, mint, LOW)
    body = res.json()
    assert res.status_code == 200
    assert body["same_speaker"] is True and body["score"] >= body["threshold"] == Settings.threshold
    assert [(v.same_speaker, v.score, v.threshold) for v in db.logs] == [(True, body["score"], body["threshold"])]


def test_no_match(client, mint, db):
    enroll(client, mint)
    res = verify(client, mint, HIGH)
    body = res.json()
    assert res.status_code == 200
    assert body["same_speaker"] is False and body["score"] < body["threshold"]
    assert [(v.same_speaker, v.score) for v in db.logs] == [(False, body["score"])]


def test_no_enrolment(client, mint, db, transit):
    res = verify(client, mint)
    assert res.status_code == 404 and res.json()["error"] == "not_enrolled"
    assert "score" not in res.json() and "same_speaker" not in res.json()
    assert db.logs == [] and transit.calls == []  # nothing was scored, and no key was used


@pytest.mark.parametrize("score, same", [(0.6001, True), (0.6, True), (0.5999, False)])
def test_the_set_threshold_decides_and_is_inclusive(make_app, asr, mint, monkeypatch, score, same):
    monkeypatch.setattr("app.main.cosine", lambda stored, fresh: score)
    with TestClient(make_app(threshold=0.6)) as c:
        c.headers.update(AUTH_A)
        c.asr = asr
        enroll(c, mint)
        body = verify(c, mint).json()
    assert body["same_speaker"] is same and body["threshold"] == 0.6 and body["score"] == score


def test_the_threshold_comes_from_the_environment():
    assert Settings.from_env({"SAME_SPEAKER_THRESHOLD": "0.6"}).threshold == 0.6
    assert Settings.from_env({}).threshold == 0.25
