import threading
import time

import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.batch import parse_labels
from app.errors import ServiceError
from app.main import create_app
from conftest import AUTH, make_settings
from synth import HIGH, LOW, FakeEmbedder, voice, wav_bytes

HEADER = "call_id,file_path,staff_id,staff_channel,staff_start,staff_end\n"


def request_files():
    stereo = np.stack([voice(HIGH, 4), voice(LOW, 4, seed=3)], axis=1)
    rows = [
        ("c1", "staff_01,,0,4", voice(LOW, 4, seed=1)),
        ("c2", "staff_01,1,,", stereo),
        ("c3", "staff_02,,0,4", voice(HIGH, 4, seed=2)),
        ("c4", "staff_02,,0,4", voice(HIGH, 5, seed=4)),
        ("short", "staff_02,,0,2", voice(HIGH, 5)),
        ("nosegment", "staff_01,,,", voice(LOW, 4)),
        ("nochannel", "staff_01,,,", stereo),
    ]
    # Windows-style paths in the labels, plain names in the uploads.
    labels = HEADER + "".join(f"{c},recordings\\{c}.wav,{rest}\n" for c, rest, _ in rows)
    return [("labels", ("labels.csv", labels.encode()))] + [("files", (f"{c}.wav", wav_bytes(data))) for c, _, data in rows]


def wait(client, job_id):
    for _ in range(200):
        body = client.get(f"/api/v1/batch-report/{job_id}").json()
        if body["status"] != "running":
            return body
        time.sleep(0.05)
    raise AssertionError("job did not finish")


def test_batch_report_and_delete(client, uploads):
    started = client.post("/api/v1/batch-report", files=request_files())
    assert started.status_code == 202
    body = wait(client, started.json()["id"])
    assert body["status"] == "done"
    r = body["report"]
    assert r["calls_used"] == 4 and r["pairs_total"] == 6
    assert r["same_speaker"]["count"] == 2 and r["different_speaker"]["count"] == 4
    assert r["eer"] == 0 and r["different_speaker"]["max"] < r["suggested_threshold"] < r["same_speaker"]["min"]
    assert {s["call_id"]: s["reason"] for s in r["skipped"]} == {
        "short": "insufficient_speech", "nosegment": "mono_without_segment", "nochannel": "channel_required"}
    assert "embedding" not in str(body)
    base = f"/api/v1/batch-report/{body['id']}"
    assert "## Skipped calls" in client.get(f"{base}?format=markdown").text
    assert client.get(f"{base}?format=histogram").content.startswith(b"\x89PNG")
    assert list(uploads.iterdir()) == []

    assert client.delete("/api/v1/data").json()["jobs_deleted"] == 1
    assert client.get(base).status_code == 404


def test_delete_stops_a_running_job(uploads):
    entered, release = threading.Event(), threading.Event()

    class Slow(FakeEmbedder):
        def embed(self, wav):
            entered.set()
            release.wait(10)
            return super().embed(wav)

    with TestClient(create_app(make_settings(uploads), Slow())) as c:
        c.headers.update(AUTH)
        job = c.post("/api/v1/batch-report", files=request_files()).json()
        assert entered.wait(10)
        assert c.post("/api/v1/batch-report", files=request_files()).status_code == 409
        threading.Timer(0.3, release.set).start()
        assert c.delete("/api/v1/data").json()["ok"] is True
        assert c.get(f"/api/v1/batch-report/{job['id']}").status_code == 404
        assert list(uploads.iterdir()) == []


def test_missing_upload(client, uploads):
    res = client.post("/api/v1/batch-report", files=[
        ("labels", ("labels.csv", (HEADER + "c1,c1.wav,staff_01,,,\n").encode())),
        ("files", ("other.wav", wav_bytes(voice(LOW, 4)))),
    ])
    assert res.status_code == 422 and res.json()["error"] == "missing_files"
    assert list(uploads.iterdir()) == []


@pytest.mark.parametrize("text", [
    "call_id,file_path\nc1,a.wav\n",
    HEADER,
    HEADER + "c1,a.wav,Jane Doe,,,\n",
    HEADER + "c1,a.wav,staff_01,left,,\n",
    HEADER + "c1,a.wav,staff_01,,9,3\n",
    HEADER + "c1,a.wav,staff_01,,,\nc1,b.wav,staff_01,,,\n",
])
def test_bad_labels(text):
    with pytest.raises(ServiceError) as e:
        parse_labels(text)
    assert e.value.code == "bad_labels"


def test_optional_label_columns():
    (label,) = parse_labels("call_id,file_path,staff_id\nc1,C:\\calls\\a.wav,staff_01\n")
    assert (label.file_name, label.channel, label.start, label.end) == ("a.wav", None, None, None)
