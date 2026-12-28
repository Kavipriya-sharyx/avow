"""REAL speech through the real Whisper and ECAPA models (the anti-spoof model is faked here: this is about the digits). Runs inside the image, with recordings of a person.

Put WAV files of someone saying the sentence with the digits 8 3 1 5 in data/challenge/ (git-ignored):
8315.wav (English) and 8315_ta.wav (Tamil). Set RUN_REAL_SPEECH=1 and REAL_SPEECH_DIR to that folder.
"""

import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import challenge
from app.main import create_app
from conftest import AUTH_A, make_settings
from fakes import FakeDetector

pytestmark = pytest.mark.skipif(os.environ.get("RUN_REAL_SPEECH") != "1", reason="set RUN_REAL_SPEECH=1 and REAL_SPEECH_DIR (real recordings needed)")


@pytest.fixture(scope="module")
def models():
    from app.asr import WhisperTranscriber
    from app.model import SpeechBrainEmbedder

    return SpeechBrainEmbedder(os.environ.get("MODEL_DIR", "/opt/model")), WhisperTranscriber(os.environ.get("ASR_MODEL_DIR", "/opt/asr"))


@pytest.mark.parametrize("name", ["8315.wav", "8315_ta.wav"])
def test_real_speech(name, models, customers, transit, db, mint, monkeypatch):
    path = Path(os.environ.get("REAL_SPEECH_DIR", "data/challenge")) / name
    if not path.exists():
        pytest.skip(f"no recording {name}")
    audio = path.read_bytes()
    embedder, asr = models
    queue = ["4729", "8315"]
    monkeypatch.setattr(challenge, "new_digits", lambda: queue.pop(0))
    with TestClient(create_app(make_settings(), embedder, customers=customers, transit=transit, store=db, transcriber=asr, detector=FakeDetector())) as c:
        c.headers.update(AUTH_A)

        def post(route, **form):
            files = {"file": ("a.wav", audio)} if route != "challenge" else None
            return c.post(f"/api/v1/{route}", files=files, data={"speaker_id": "staff_01", "consent": mint("staff_01"), **form})

        assert post("enroll").status_code == 201  # the same recording, so only the digits are in question
        wrong = post("verify", challenge_id=post("challenge").json()["challenge_id"]).json()
        assert wrong["passed"] is False and wrong["reason"] == "challenge_mismatch"
        right = post("verify", challenge_id=post("challenge").json()["challenge_id"]).json()
        assert right["passed"] is True and right["reason"] is None
