"""The spoken challenge, with a FAKE speech recogniser and synthetic tones. Real speech: test_real_speech.py."""

import logging
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pytest
from fastapi.testclient import TestClient

from app import challenge
from app.asr import clear_text
from app.config import Settings
from app.errors import ServiceError
from conftest import AUTH_A, AUTH_B
from synth import HIGH, LOW, silence, voice, wav_bytes

SPEAKER = "staff_01"
SPOKEN = "My verification code is "


@pytest.fixture
def digits(monkeypatch):
    """The next challenges get these digits, in order."""
    queue = []
    monkeypatch.setattr(challenge, "new_digits", lambda: queue.pop(0) if queue else "9999")
    return queue


@pytest.fixture
def enrolled(client, mint):
    enroll(client, mint)
    return client


def enroll(client, mint, headers=None, customer="cust_a", speaker=SPEAKER):
    res = client.post("/api/v1/enroll", headers=headers or {}, files={"file": ("a.wav", wav_bytes(voice(LOW, 4, seed=1)))},
                      data={"speaker_id": speaker, "consent": mint(speaker, customer=customer)})
    assert res.status_code == 201


def ask(client, mint, headers=None, customer="cust_a", speaker=SPEAKER):
    return client.post("/api/v1/challenge", headers=headers or {}, data={"speaker_id": speaker, "consent": mint(speaker, customer=customer)})


def verify(client, mint, challenge_id, pitch=LOW, data=None, headers=None, customer="cust_a", speaker=SPEAKER):
    form = {"speaker_id": speaker, "consent": mint(speaker, customer=customer), "challenge_id": challenge_id}
    return client.post("/api/v1/verify", headers=headers or {}, data=form,
                       files={"file": ("v.wav", data or wav_bytes(voice(pitch, 5, seed=9)))})


def test_the_challenge(enrolled, mint, monkeypatch):
    monkeypatch.setattr("app.challenge.secrets.randbelow", lambda n: 472)
    res = ask(enrolled, mint)
    body = res.json()
    assert res.status_code == 201 and body["digits"] == "0472" and body["expires_in"] == 60
    assert set(body) == {"challenge_id", "digits", "expires_at", "expires_in"}


def test_the_challenge_needs_consent_first(client):
    res = client.post("/api/v1/challenge", data={"speaker_id": SPEAKER, "consent": ""})
    assert res.status_code == 403 and res.json()["error"] == "consent_required"


def test_the_challenge_needs_an_enrolled_speaker(client, mint):
    assert ask(client, mint).json()["error"] == "not_enrolled"


def test_correct_digits_and_same_speaker_pass(enrolled, mint, asr, digits, db):
    digits.append("8315")
    cid = ask(enrolled, mint).json()["challenge_id"]
    asr.text = SPOKEN + "8 3 1 5"
    body = verify(enrolled, mint, cid).json()
    assert body["passed"] is True and body["reason"] is None and body["same_speaker"] is True
    assert db.challenges[cid].digits == ""  # erased once used


def test_a_recording_of_a_different_challenge_fails(enrolled, mint, asr, digits, db):
    digits.extend(["8315", "4729"])
    ask(enrolled, mint)
    second = ask(enrolled, mint).json()["challenge_id"]
    asr.text = SPOKEN + "8 3 1 5"  # the recording made for the first one, same speaker
    res = verify(enrolled, mint, second)
    assert res.status_code == 200
    assert res.json() == {"passed": False, "reason": "challenge_mismatch", "speaker_id": SPEAKER, "advisory": True}
    assert db.logs == []  # no voice score was computed


def test_correct_digits_and_a_different_speaker_fail(enrolled, mint, asr, digits):
    digits.append("8315")
    cid = ask(enrolled, mint).json()["challenge_id"]
    asr.text = "8315"
    body = verify(enrolled, mint, cid, pitch=HIGH).json()
    assert body["passed"] is False and body["reason"] == "speaker_mismatch" and body["same_speaker"] is False


def test_two_voices_cannot_combine_digits_and_enrolled_voice(make_app, mint, asr, digits, db):
    class TwoSpeakers:
        def turns(self, wav, *, detect_speakers=False):
            assert detect_speakers
            return [(0, 2, "attacker"), (2, len(wav) / 16000, "enrolled")]

    with TestClient(make_app(diarizer=TwoSpeakers())) as client:
        client.headers.update(AUTH_A)
        enroll(client, mint)
        digits.append("8315")
        cid = ask(client, mint).json()["challenge_id"]
        asr.text = "8 3 1 5"
        mixed = wav_bytes(np.concatenate([voice(HIGH, 2, seed=2), voice(LOW, 4, seed=9)]))
        res = verify(client, mint, cid, data=mixed)
        assert res.json() == {"passed": False, "reason": "multiple_speakers", "speaker_id": SPEAKER, "advisory": True}
        assert db.logs == []


def test_an_expired_challenge_fails(enrolled, mint, asr, db):
    cid = ask(enrolled, mint).json()["challenge_id"]
    c = db.challenges[cid]
    db.challenges[cid] = type(c)(c.id, c.customer_id, c.speaker_ref, c.digits, c.created_at - 61, c.expires_at - 61)
    asr.text = c.digits
    res = verify(enrolled, mint, cid)
    assert res.status_code == 410 and res.json()["error"] == "challenge_expired" and asr.heard == []


@pytest.mark.parametrize("first_attempt_passes", [True, False])
def test_a_challenge_works_once_pass_or_fail(enrolled, mint, asr, digits, first_attempt_passes):
    digits.append("8315")
    cid = ask(enrolled, mint).json()["challenge_id"]
    asr.text = "8315" if first_attempt_passes else "1111"
    assert verify(enrolled, mint, cid).json()["passed"] is first_attempt_passes
    asr.text = "8315"
    res = verify(enrolled, mint, cid)
    assert res.status_code == 409 and res.json()["error"] == "challenge_used"


def test_bad_audio_still_uses_up_the_challenge(enrolled, mint, asr):
    cid = ask(enrolled, mint).json()["challenge_id"]
    assert verify(enrolled, mint, cid, data=b"not audio").json()["error"] == "bad_audio"
    assert verify(enrolled, mint, cid).json()["error"] == "challenge_used"


def test_another_customers_challenge_fails_and_stays_usable(enrolled, mint, asr, digits):
    enroll(enrolled, mint, headers=AUTH_B, customer="cust_b")  # the same speaker id in both customers
    digits.append("8315")
    cid = ask(enrolled, mint).json()["challenge_id"]
    asr.text = "8315"
    res = verify(enrolled, mint, cid, headers=AUTH_B, customer="cust_b")
    assert res.status_code == 404 and res.json()["error"] == "challenge_not_found" and asr.heard == []
    assert verify(enrolled, mint, cid).json()["passed"] is True  # B's attempt did not use up A's challenge


def test_another_speakers_or_an_unknown_challenge_fails(enrolled, mint, asr):
    enroll(enrolled, mint, speaker="staff_02")
    cid = ask(enrolled, mint).json()["challenge_id"]
    assert verify(enrolled, mint, cid, speaker="staff_02").json()["error"] == "challenge_not_found"
    assert verify(enrolled, mint, "no-such-id").json()["error"] == "challenge_not_found"
    res = verify(enrolled, mint, "")
    assert res.status_code == 422 and res.json()["error"] == "challenge_required"


@pytest.mark.parametrize("heard", [
    "0472", "0 4 7 2.", "zero four seven two", "My verification code is 0-4-7-2", "zero 4 seven 2",
    "என் சரிபார்ப்பு எண் பூஜ்ஜியம் நாலு ஏழு ரெண்டு", "பூஜ்யம் நான்கு ஏழு இரண்டு", "௦ ௪ ௭ ௨", "என் code zero நாலு seven ரெண்டு",
])
def test_a_leading_zero_in_english_and_tamil(enrolled, mint, asr, digits, heard):
    digits.append("0472")
    cid = ask(enrolled, mint).json()["challenge_id"]
    asr.text = heard
    assert verify(enrolled, mint, cid).json()["passed"] is True


@pytest.mark.parametrize("heard", [
    "472", "04725", "0 4 7 2 2", "0 4 7 2 and 9", "0 4 7 2 twenty", "0 4 7 2 hundred", "zero four seventy two",
    "double zero 4 7 2", "பூஜ்ஜியம் நாலு ஏழு ரெண்டு நூறு", "0427", "oh four seven two", "", None,
])
def test_extra_missing_reordered_or_unclear_digits_fail(enrolled, mint, asr, digits, heard):
    digits.append("0472")
    cid = ask(enrolled, mint).json()["challenge_id"]
    asr.text = heard
    assert verify(enrolled, mint, cid).json()["reason"] == "challenge_mismatch"


def test_silence_fails(enrolled, mint, asr):
    cid = ask(enrolled, mint).json()["challenge_id"]
    res = verify(enrolled, mint, cid, data=wav_bytes(silence(6)))
    assert res.status_code == 422 and res.json()["error"] == "insufficient_speech" and asr.heard == []


def test_the_asr_hears_the_audio_before_silence_removal(enrolled, mint, asr):
    cid = ask(enrolled, mint).json()["challenge_id"]
    data = wav_bytes(np.concatenate([voice(LOW, 2), silence(2), voice(LOW, 2)]))
    verify(enrolled, mint, cid, data=data)
    assert asr.heard == [6 * 16_000]


def test_a_long_recording_is_refused(enrolled, mint, asr):
    cid = ask(enrolled, mint).json()["challenge_id"]
    res = verify(enrolled, mint, cid, data=wav_bytes(voice(LOW, 31)))
    assert res.status_code == 413 and res.json()["error"] == "audio_too_long" and asr.heard == []


def test_an_asr_error_fails_and_leaks_nothing(enrolled, mint, asr, db, caplog):
    cid = ask(enrolled, mint).json()["challenge_id"]
    asr.error = RuntimeError("heard: 8 3 1 5 secret words")
    log = logging.getLogger("speaker")
    log.propagate = True
    try:
        with caplog.at_level(logging.DEBUG):
            res = verify(enrolled, mint, cid)
    finally:
        log.propagate = False
    assert res.status_code == 503 and res.json()["error"] == "asr_unavailable" and db.logs == []
    assert "RuntimeError" in caplog.text and "secret words" not in caplog.text


def test_logs_hold_no_digits_or_transcript(enrolled, mint, asr, digits, caplog):
    digits.append("8315")
    log = logging.getLogger("speaker")
    log.propagate = True
    try:
        with caplog.at_level(logging.DEBUG):
            cid = ask(enrolled, mint).json()["challenge_id"]
            asr.text = "private words 8 3 1 5"
            assert verify(enrolled, mint, cid).json()["passed"] is True
    finally:
        log.propagate = False
    messages = [r.getMessage().split(" ms=")[0] for r in caplog.records if r.name == "speaker"]
    assert any("route=/api/v1/challenge" in m for m in messages)
    assert not any(n in m for m in messages for n in ("8315", "8 3 1 5", "private words"))


# ---- Rate limit ------------------------------------------------------------------------------------------------------------
def test_challenges_are_limited_per_customer_and_speaker(enrolled, mint, db):
    assert (Settings.challenge_limit, Settings.challenge_window_seconds) == (5, 600)
    enroll(enrolled, mint, speaker="staff_02")
    enroll(enrolled, mint, headers=AUTH_B, customer="cust_b")
    assert [ask(enrolled, mint).status_code for _ in range(5)] == [201] * 5
    res = ask(enrolled, mint)
    assert res.status_code == 429 and res.json()["error"] == "too_many_challenges" and "digits" not in res.json()
    assert ask(enrolled, mint, speaker="staff_02").status_code == 201
    assert ask(enrolled, mint, headers=AUTH_B, customer="cust_b").status_code == 201
    for key, c in list(db.challenges.items()):  # ten minutes later
        db.challenges[key] = type(c)(c.id, c.customer_id, c.speaker_ref, c.digits, c.created_at - 601, c.expires_at - 601)
    assert ask(enrolled, mint).status_code == 201


def test_using_a_challenge_does_not_give_the_allowance_back(enrolled, mint, asr):
    for _ in range(5):
        cid = ask(enrolled, mint).json()["challenge_id"]
        asr.text = "1"
        verify(enrolled, mint, cid)
    assert ask(enrolled, mint).status_code == 429


def test_the_limit_and_lifetime_are_configurable(make_app, asr, mint):
    env = Settings.from_env({"CHALLENGE_LIMIT": "2", "CHALLENGE_TTL_SECONDS": "30", "CHALLENGE_WINDOW_SECONDS": "120"})
    assert (env.challenge_limit, env.challenge_ttl_seconds, env.challenge_window_seconds) == (2, 30, 120)
    with TestClient(make_app(challenge_limit=2, challenge_ttl_seconds=30)) as c:
        c.headers.update(AUTH_A)
        enroll(c, mint)
        assert ask(c, mint).json()["expires_in"] == 30
        assert [ask(c, mint).status_code, ask(c, mint).status_code] == [201, 429]


def test_parallel_attempts_use_a_challenge_once(enrolled, mint, db):
    body = ask(enrolled, mint).json()

    def use(_):
        try:
            return db.use_challenge(body["challenge_id"], "cust_a", SPEAKER, body["expires_at"] - 30)
        except ServiceError as e:
            return e.code

    with ThreadPoolExecutor(16) as pool:
        got = list(pool.map(use, range(64)))
    assert got.count(body["digits"]) == 1 and got.count("challenge_used") == 63


def test_deleting_a_speaker_removes_their_challenges(enrolled, mint, db):
    ask(enrolled, mint)
    enrolled.delete(f"/api/v1/speakers/{SPEAKER}")
    assert db.challenges == {}


def test_unsure_speech_recognition_counts_as_unclear():
    class Segment:
        def __init__(self, text="8315", avg_logprob=-0.2, no_speech_prob=0.1, compression_ratio=1.0):
            self.text, self.avg_logprob, self.no_speech_prob, self.compression_ratio = text, avg_logprob, no_speech_prob, compression_ratio

    assert clear_text([Segment()]) == "8315"
    assert clear_text([]) is None
    for bad in (Segment(avg_logprob=-1.5), Segment(no_speech_prob=0.9), Segment(compression_ratio=3.0)):
        assert clear_text([Segment(), bad]) is None
