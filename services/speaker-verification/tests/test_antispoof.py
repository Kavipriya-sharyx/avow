"""Spoof detection in /verify and in the report, with a FAKE detector. The real model: the last two tests."""

import logging
import os
import sys
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from app import antispoof
from app.config import Settings
from conftest import AUTH_A, answer_challenge
from synth import HIGH, LOW, silence, voice, wav_bytes

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import spoof_report  # noqa: E402

SPEAKER = "staff_01"
real_model = pytest.mark.skipif(os.environ.get("RUN_REAL_MODEL") != "1", reason="set RUN_REAL_MODEL=1 and ANTISPOOF_MODEL_DIR")


def enroll(client, mint):
    res = client.post("/api/v1/enroll", files={"file": ("a.wav", wav_bytes(voice(LOW, 4, seed=1)))},
                      data={"speaker_id": SPEAKER, "consent": mint(SPEAKER)})
    assert res.status_code == 201


def verify(client, mint, data=None, challenge_id=None):
    cid = challenge_id if challenge_id is not None else answer_challenge(client, mint, SPEAKER)
    return client.post("/api/v1/verify", files={"file": ("v.wav", data or wav_bytes(voice(LOW, 5, seed=9)))},
                       data={"speaker_id": SPEAKER, "consent": mint(SPEAKER), "challenge_id": cid})


@pytest.fixture
def scored(monkeypatch):
    """Counts how often the speaker match runs."""
    calls = []
    monkeypatch.setattr("app.main.cosine", lambda stored, fresh: calls.append(1) or 0.9)
    return calls


def test_real_speech_goes_on_to_the_speaker_match(client, mint, db, spoof, scored):
    enroll(client, mint)
    body = verify(client, mint).json()
    assert body["passed"] is True and body["score"] == 0.9
    assert len(spoof.heard) == 1 and scored == [1] and len(db.logs) == 1


@pytest.fixture
def client(make_app, asr, spoof):
    """These tests are about flagging, so it is switched on: the default threshold flags nothing."""
    with TestClient(make_app(antispoof_threshold=0.5)) as c:
        c.headers.update(AUTH_A)
        c.asr, c.spoof = asr, spoof
        yield c


def test_zero_flags_nothing(make_app, asr, spoof, mint, scored):
    spoof.value = 0.0
    with TestClient(make_app(antispoof_threshold=0.0)) as c:
        c.headers.update(AUTH_A)
        c.asr = asr
        enroll(c, mint)
        assert verify(c, mint).json()["passed"] is True
    assert len(spoof.heard) == 1  # the model still runs


def test_spoof_is_flagged_and_the_speaker_is_not_scored(client, mint, db, spoof, scored, transit):
    enroll(client, mint)
    transit.calls.clear()
    spoof.value = 0.01
    res = verify(client, mint)
    assert res.status_code == 200
    assert res.json() == {"passed": False, "reason": "spoof_detected", "speaker_id": SPEAKER, "advisory": True}
    assert scored == [] and db.logs == [] and "decrypt" not in transit.calls


@pytest.mark.parametrize("score, passed", [(0.4999, False), (0.5, True), (0.5001, True)])
def test_the_threshold_is_inclusive(client, mint, spoof, scored, score, passed):
    enroll(client, mint)
    spoof.value = score
    body = verify(client, mint).json()
    assert body["passed"] is passed and body["reason"] == (None if passed else "spoof_detected")


def test_the_threshold_comes_from_the_environment(make_app, asr, spoof, mint, scored):
    assert Settings.from_env({}).antispoof_threshold == 0.5
    assert Settings.from_env({"ANTISPOOF_THRESHOLD": "0.8"}).antispoof_threshold == 0.8
    spoof.value = 0.7
    with TestClient(make_app(antispoof_threshold=0.8)) as c:
        c.headers.update(AUTH_A)
        c.asr = asr
        enroll(c, mint)
        assert verify(c, mint).json()["reason"] == "spoof_detected"


@pytest.mark.parametrize("bad", ["nan", "-0.1", "1.5"])
def test_a_threshold_that_is_not_a_probability_is_refused(bad):
    with pytest.raises(ValueError):
        Settings.from_env({"ANTISPOOF_THRESHOLD": bad})


@pytest.mark.parametrize("value, error", [(0.99, RuntimeError("secret words")), (float("nan"), None), (1.7, None)])
def test_a_model_error_never_passes(client, mint, db, spoof, scored, caplog, value, error):
    enroll(client, mint)
    spoof.value, spoof.error = value, error
    logging.getLogger("speaker").addHandler(caplog.handler)
    try:
        cid = answer_challenge(client, mint, SPEAKER)
        res = verify(client, mint, challenge_id=cid)
    finally:
        logging.getLogger("speaker").removeHandler(caplog.handler)
    assert res.status_code == 503 and res.json()["error"] == "antispoof_unavailable"
    assert scored == [] and db.logs == [] and "secret words" not in caplog.text
    assert verify(client, mint, challenge_id=cid).json()["error"] == "challenge_used"


def test_a_model_that_did_not_load_is_503_and_keeps_the_challenge(customers, transit, db, asr, mint, monkeypatch):
    from app.main import create_app
    from conftest import make_settings
    from synth import FakeEmbedder

    def broken(_folder):
        raise OSError("no weights")

    monkeypatch.setattr("app.main.AasistDetector", broken)
    with TestClient(create_app(make_settings(), FakeEmbedder(), customers=customers, transit=transit, store=db, transcriber=asr)) as c:
        c.headers.update(AUTH_A)
        c.asr = asr
        enroll(c, mint)
        cid = answer_challenge(c, mint, SPEAKER)
        res = verify(c, mint, challenge_id=cid)
    assert res.status_code == 503 and res.json()["error"] == "antispoof_unavailable"
    assert db.challenges[cid].digits != ""  # not used up


def test_wrong_digits_stop_before_the_anti_spoof(client, mint, spoof, scored):
    enroll(client, mint)
    cid = answer_challenge(client, mint, SPEAKER)
    client.asr.text = "hello"
    assert verify(client, mint, challenge_id=cid).json()["reason"] == "challenge_mismatch"
    assert spoof.heard == [] and scored == []


def test_the_anti_spoof_hears_the_audio_before_silence_removal(client, mint, spoof, scored):
    enroll(client, mint)
    data = wav_bytes(np.concatenate([voice(LOW, 4, seed=9), silence(2)]))
    assert verify(client, mint, data).json()["passed"] is True
    assert spoof.heard == [6 * 16_000]


@pytest.mark.parametrize("length", [1, 16_000, antispoof.INPUT_SAMPLES, antispoof.INPUT_SAMPLES + 1, 200_000])
def test_pieces_cover_the_whole_recording(length):
    wav = np.arange(length, dtype=np.float32)
    parts = antispoof.windows(wav)
    assert all(len(p) == antispoof.INPUT_SAMPLES for p in parts)
    assert set(np.concatenate(parts).astype(int)) == set(range(length))
    if length < antispoof.INPUT_SAMPLES:  # repeated, not padded with silence
        assert len(parts) == 1 and parts[0][length % antispoof.INPUT_SAMPLES] == 0


def test_no_audio_is_an_error():
    with pytest.raises(ValueError):
        antispoof.windows(np.zeros(0, dtype=np.float32))


class ByLoudness:
    def score(self, wav):
        return 0.9 if np.abs(wav).max() > 0.1 else 0.1


def test_the_report(tmp_path):
    files = {"real": [1.0, 0.1], "replayed": [0.1, 0.1, 1.0, 1.0], "cloned": []}
    for folder, gains in files.items():
        (tmp_path / folder).mkdir()
        for i, gain in enumerate(gains):
            (tmp_path / folder / f"{i}.wav").write_bytes(wav_bytes(gain * voice(LOW, 2)))
    (tmp_path / "real" / "broken.wav").write_bytes(b"not audio")
    (tmp_path / "real" / "notes.txt").write_text("ignored")
    text = spoof_report.markdown(spoof_report.score_folders(tmp_path, ByLoudness(), 0.5), 0.5)
    assert "| Replay catch rate | 2 | 4 | 50.0% | 0 |" in text
    assert "| Clone catch rate | 0 | 0 | not measured (no files) | 0 |" in text
    assert "| False alarm rate on real audio | 1 | 2 | 50.0% | 1 |" in text
    assert antispoof.MODEL_COMMIT[:7] in text and "| replayed | 0.wav | 0.1000 | spoof |" in text


@pytest.mark.real_model
@real_model
def test_the_real_model_loads_and_scores():
    model = antispoof.AasistDetector(os.environ.get("ANTISPOOF_MODEL_DIR", "/opt/antispoof"))
    for seconds in (1, 4, 11):  # repeated, one piece, several pieces
        wav = voice(HIGH, seconds)
        score = model.score(wav)
        assert 0.0 <= score <= 1.0 and model.score(wav) == score


@pytest.mark.real_model
@real_model
def test_the_real_model_scores_real_recordings():
    folder = Path(os.environ.get("SPOOF_DIR", "data/spoof")) / "real"
    paths = [p for p in sorted(folder.glob("*")) if p.suffix.lower() in spoof_report.EXTENSIONS]
    if not paths:
        pytest.skip(f"no recordings in {folder}")
    model = antispoof.AasistDetector(os.environ.get("ANTISPOOF_MODEL_DIR", "/opt/antispoof"))
    assert all(0.0 <= model.score(spoof_report.load(p)) <= 1.0 for p in paths)
