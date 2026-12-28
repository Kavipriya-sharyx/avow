"""/identify: exactly one of FAKE, a name, NOT_MATCHED or RETRY. Synthetic tones and a FAKE detector."""

import json
import sys
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.identify import average
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from conftest import AUTH_A
from synth import HIGH, LOW, silence, voice, wav_bytes

THIRD = 173.0  # a "voice" that is neither


@pytest.fixture
def app_client(make_app, asr, spoof):
    with TestClient(make_app(threshold=0.9, antispoof_threshold=0.5)) as c:
        c.headers.update(AUTH_A)
        c.spoof = spoof
        yield c


def enroll(client, mint, speaker, pitch, clips=3):
    files = [("file", (f"{i}.wav", wav_bytes(voice(pitch, 4, seed=i)))) for i in range(clips)]
    res = client.post("/api/v1/enroll", files=files, data={"speaker_id": speaker, "consent": mint(speaker)})
    assert res.status_code == 201, res.text
    return res


@pytest.fixture
def two(app_client, mint):
    enroll(app_client, mint, "kavi", LOW)
    enroll(app_client, mint, "loga", HIGH)
    return app_client


def identify(client, mint, data, speakers=("kavi", "loga"), consents=None):
    consents = consents or {s: mint(s) for s in speakers}
    return client.post("/api/v1/identify", files={"file": ("a.wav", data)}, data={"consents": json.dumps(consents)})


def say(pitch, seconds=5):
    return wav_bytes(voice(pitch, seconds, seed=9))


@pytest.mark.parametrize("pitch, result", [(LOW, "KAVI"), (HIGH, "LOGA"), (THIRD, "NOT_MATCHED")])
def test_who_is_speaking(two, mint, pitch, result):
    assert identify(two, mint, say(pitch)).json() == {"result": result, "advisory": True}


def test_the_closest_person_is_not_enough(make_app, asr, mint):
    with TestClient(make_app(threshold=1.0)) as c:
        c.headers.update(AUTH_A)
        enroll(c, mint, "kavi", LOW)
        assert identify(c, mint, say(LOW), speakers=["kavi"]).json()["result"] == "NOT_MATCHED"


def test_a_fake_kavi_with_a_high_speaker_score_is_fake(two, mint, transit, monkeypatch):
    monkeypatch.setattr("app.identify.cosine", lambda stored, fresh: 1.0)
    two.spoof.value = 0.01
    transit.calls.clear()
    assert identify(two, mint, say(LOW)).json()["result"] == "FAKE"
    assert "decrypt" not in transit.calls  # the voice was not even looked at


@pytest.mark.parametrize("data", [wav_bytes(silence(5)), wav_bytes(voice(LOW, 1)), b"junk"], ids=["silent", "short", "unreadable"])
def test_unusable_audio_is_retry(two, mint, data):
    res = identify(two, mint, data)
    assert res.status_code == 200 and res.json()["result"] == "RETRY"


@pytest.mark.parametrize("value, error", [(0.99, RuntimeError("x")), (float("nan"), None)])
def test_a_spoof_model_failure_is_retry(two, mint, value, error):
    two.spoof.value, two.spoof.error = value, error
    assert identify(two, mint, say(LOW)).json()["result"] == "RETRY"


@pytest.mark.parametrize("broken", ["raises", "nan"])
def test_a_speaker_model_failure_is_retry(two, mint, monkeypatch, broken):
    if broken == "raises":
        def fail(self, wav):
            raise RuntimeError("x")
        monkeypatch.setattr("synth.FakeEmbedder.embed", fail)
    else:
        monkeypatch.setattr("app.identify.cosine", lambda stored, fresh: float("nan"))
    assert identify(two, mint, say(LOW)).json()["result"] == "RETRY"


def test_every_candidate_needs_consent(two, mint):
    res = identify(two, mint, say(LOW), consents={"kavi": mint("kavi"), "loga": ""})
    assert res.status_code == 403 and res.json()["error"] == "consent_required"


@pytest.mark.parametrize("names", [["kavi", "KAVI"], ["fake"], ["retry"]])
def test_speaker_ids_cannot_be_confused_with_each_other_or_with_a_result(app_client, mint, names):
    assert identify(app_client, mint, say(LOW), speakers=names).json()["error"] == "bad_speaker"


def test_a_voiceprint_from_several_clips_is_their_average(app_client, mint, db, monkeypatch):
    seen = []
    monkeypatch.setattr("app.main.average", lambda vectors: seen.append(len(vectors)) or average(vectors))
    assert enroll(app_client, mint, "kavi", LOW, clips=3).json()["speech_seconds"] > 11
    assert seen == [3]
    a, b = np.zeros(192), np.zeros(192)
    a[0], b[1] = 5.0, 1.0  # loudness of one clip's vector must not make it count for more
    assert average([a, b])[0] == pytest.approx(average([a, b])[1])


def test_the_evaluation_never_tests_on_enrolment_or_threshold_clips(tmp_path):
    import identify_eval

    def make(folder, *names):
        (tmp_path / folder).mkdir(parents=True, exist_ok=True)
        for name in names:
            (tmp_path / folder / name).write_bytes(b"x")

    make("challenge/voices", *[f"{p}_{i:02d}.m4a" for p in ("kavi", "loga") for i in range(1, 11)])
    make("spoof/cloned", "chatterbox_01.wav", "chatterbox_02.wav")
    make("spoof/replayed")
    for person in ("abi", "bala", "kavi", "loga"):
        make(f"recordings/{person}", f"{person}.mp4")
    parts = identify_eval.split(tmp_path)
    enrol = {p for files in parts["enrol"].values() for p in files}
    threshold, test = {p for *_, p in parts["threshold"]}, {p for *_, p in parts["test"]}
    assert len(enrol) == 8 and threshold and test
    assert not (enrol & threshold or enrol & test or threshold & test)


def test_the_threshold_rule():
    import identify_eval

    assert identify_eval.pick([0.8, 0.9], [0.2, 0.6]) == pytest.approx(0.7)  # separable: the middle of the gap
    assert identify_eval.pick([0.4, 0.9], [0.1, 0.6]) == pytest.approx(0.75)  # a tie goes to the higher cut
