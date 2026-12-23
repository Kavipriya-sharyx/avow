"""No audio stays on disk, and our own code never writes it there.

A Python audit hook records every file opened for writing while a request runs. Small uploads must
cause none at all. An upload over 1 MiB makes the multipart library spool to the temp folder, which
here is a test folder standing in for the container's tmpfs: it may be written during the request
and must be empty after it, on success and on error.
"""

import json
import os
import sys
import tempfile

import numpy as np
import pytest

from conftest import AUTH_A, answer_challenge
from synth import HIGH, LOW, voice, wav_bytes

sys.dont_write_bytecode = True  # a lazy import must not write a .pyc during a recorded request
WRITES: list = []
RECORDING = [False]


def _hook(event, args):
    if RECORDING[0] and event == "open":
        path, mode, flags = args
        writing = (isinstance(mode, str) and any(c in mode for c in "wax+")) or (isinstance(flags, int) and flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_APPEND))
        if writing:
            WRITES.append(str(path))


sys.addaudithook(_hook)


@pytest.fixture
def recorded():
    WRITES.clear()
    RECORDING[0] = True
    yield WRITES
    RECORDING[0] = False


def enroll(client, mint, data, speaker="staff_01"):
    return client.post("/api/v1/enroll", files={"file": ("a.wav", data)}, data={"speaker_id": speaker, "consent": mint(speaker)})


def verify(client, mint, data, speaker="staff_01"):
    return client.post("/api/v1/verify", files={"file": ("a.wav", data)}, data={"speaker_id": speaker, "consent": mint(speaker), "challenge_id": answer_challenge(client, mint, speaker)})


@pytest.fixture
def warmed(client, mint):
    """One of everything first, so lazy imports and caches are not mistaken for audio writes."""
    small = wav_bytes(voice(LOW, 4))
    enroll(client, mint, small, "warm")
    verify(client, mint, small, "warm")
    enroll(client, mint, b"junk", "warm")
    return client


def test_success_writes_nothing(warmed, mint, recorded):
    small = wav_bytes(voice(LOW, 4))
    assert enroll(warmed, mint, small).status_code == 201
    assert verify(warmed, mint, small).status_code == 200
    assert recorded == []


def test_errors_write_nothing(warmed, mint, transit, recorded):
    assert enroll(warmed, mint, b"not audio").status_code == 422
    assert enroll(warmed, mint, wav_bytes(voice(LOW, 1))).status_code == 422
    assert enroll(warmed, mint, wav_bytes(np.stack([voice(LOW, 4), voice(HIGH, 4)], axis=1))).status_code == 422  # stereo, no channel
    transit.down = True
    assert enroll(warmed, mint, wav_bytes(voice(LOW, 4))).status_code == 503
    assert warmed.post("/api/v1/enroll", files={"file": ("a.wav", wav_bytes(voice(LOW, 4)))}, data={"speaker_id": "staff_01", "consent": ""}).status_code == 403
    assert recorded == []


def test_batch_writes_nothing(warmed, mint, recorded):
    labels = "call_id,file_path,staff_id\nc1,c1.wav,staff_01\nc2,c2.wav,staff_01\n"
    parts = [("labels", ("labels.csv", labels.encode())), ("consents", ("c.json", json.dumps({"staff_01": mint("staff_01")}).encode())),
             ("files", ("c1.wav", wav_bytes(voice(LOW, 4)))), ("files", ("c2.wav", wav_bytes(voice(LOW, 5, seed=2))))]
    warm = warmed.post("/api/v1/batch-report", files=parts, data={})
    assert warm.status_code == 202
    import time

    for _ in range(100):
        if warmed.get(f"/api/v1/batch-report/{warm.json()['id']}").json()["status"] != "running":
            break
        time.sleep(0.05)
    WRITES.clear()  # the first job may build matplotlib's caches; the second must not write anything
    warmed.delete("/api/v1/data")
    started = warmed.post("/api/v1/batch-report", files=parts)
    for _ in range(100):
        body = warmed.get(f"/api/v1/batch-report/{started.json()['id']}").json()
        if body["status"] != "running":
            break
        time.sleep(0.05)
    assert body["status"] == "done"
    assert recorded == []


@pytest.mark.parametrize("fail", [False, True])
def test_a_large_upload_leaves_the_temp_folder_empty(warmed, mint, transit, tmp_path, monkeypatch, recorded, fail):
    spool = tmp_path / "ram"
    spool.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(spool))
    big = wav_bytes(voice(LOW, 40))  # about 1.3 MB: over the 1 MiB limit for keeping an upload in memory
    assert len(big) > 1024 * 1024
    transit.down = fail
    res = enroll(warmed, mint, big)
    assert res.status_code == (503 if fail else 201)
    assert list(spool.iterdir()) == []
    assert all(w.startswith(str(spool)) for w in recorded), [w for w in recorded if not w.startswith(str(spool))]


def test_the_recorder_does_see_writes(recorded, tmp_path):
    """Guards against the checks above passing only because the recorder is blind."""
    (tmp_path / "x.bin").write_bytes(b"x")
    with open(tmp_path / "y.bin", "wb") as f:
        f.write(b"y")
    assert [os.path.basename(w) for w in recorded if w.startswith(str(tmp_path))] == ["x.bin", "y.bin"]
