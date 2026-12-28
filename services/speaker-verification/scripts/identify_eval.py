"""Splits data/ into enrolment, threshold and test recordings, picks both thresholds on the threshold
set only, then runs the test set through POST /api/v1/identify with the real models.

    python scripts/identify_eval.py data        (inside the image, with tests/ mounted for the fakes)

Vault and the database are stand-ins in memory; the models are real. Phone formats are converted to
16 kHz mono WAV in memory (first 30 s), because the service does not accept them. Nothing is written.

The split is fixed by file name, before any score:
  enrol      voices kavi/loga 01-04
  threshold  voices 05-07; other staff: every 1st, 3rd, ... folder; clones 01, 03, ...
  test       voices 08-10; other staff: every 2nd, 4th, ... folder; clones 02, 04, ... and any other
             clone file; extra phone and WhatsApp recordings of Kavi and Loga; all replayed files
"""

from __future__ import annotations

import io
import json
import os
import sys
import time
from pathlib import Path

import numpy as np
import soundfile as sf

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests"), str(ROOT / "scripts")]

from avow import create_receipt, generate_key_pair, public_jwk_of  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import antispoof, audio  # noqa: E402
from app.config import Settings  # noqa: E402
from app.customers import Customers  # noqa: E402
from app.identify import average  # noqa: E402
from app.main import create_app  # noqa: E402
from app.model import SpeechBrainEmbedder, cosine  # noqa: E402
from app.store import MemoryStore  # noqa: E402
from conftest import ISSUER, make_settings, sha256  # noqa: E402
from fakes import FakeTransit  # noqa: E402
from spoof_report import load  # noqa: E402

PEOPLE = ("kavi", "loga")
EXTENSIONS = {".wav", ".flac", ".ogg", ".opus", ".mp3", ".m4a", ".mp4", ".aac"}


def files(folder: Path) -> list:
    return sorted((p for p in folder.rglob("*") if p.suffix.lower() in EXTENSIONS), key=lambda p: p.name.lower())


def split(data: Path) -> dict:
    """{"enrol": {person: [paths]}, "threshold": [(label, kind, path)], "test": [...]}; kind: real, clone, replay."""
    enrol, threshold, test = {}, [], []
    for person in PEOPLE:
        own = [p for p in files(data / "challenge" / "voices") if p.name.lower().startswith(person + "_")]
        enrol[person] = own[:4]
        threshold += [(person, "real", p) for p in own[4:7]]
        test += [(person, "real", p) for p in own[7:]]
    others = sorted(d for d in (data / "recordings").iterdir() if d.is_dir() and d.name.lower() not in PEOPLE)
    for i, folder in enumerate(others):
        (threshold if i % 2 == 0 else test).extend(("other", "real", p) for p in files(folder))
    for i, path in enumerate(files(data / "spoof" / "cloned")):
        numbered = path.name.startswith("chatterbox_")
        (threshold if numbered and i % 2 == 0 else test).append(("kavi", "clone", path))
    test += [("kavi", "real", data / "challenge" / n) for n in ("8315.wav", "kavi_enroll.m4a")]
    test += [("loga", "real", data / "challenge" / "8315_friend.m4a")]
    test += [("other", "real", data / "challenge" / "test" / "test3.m4a")]
    for person in PEOPLE:
        test += [(person, "real", p) for p in files(data / "recordings" / person)]
    test += [("?", "replay", p) for p in files(data / "spoof" / "replayed")]
    test = [t for t in test if t[2].exists()]
    return {"enrol": enrol, "threshold": threshold, "test": test}


def as_wav(path: Path) -> bytes:
    buffer = io.BytesIO()
    sf.write(buffer, load(path)[: 30 * audio.SAMPLE_RATE], audio.SAMPLE_RATE, format="WAV", subtype="PCM_16")
    return buffer.getvalue()


def pick(accept: list, reject: list) -> float:
    """The cut that minimises (share of `accept` below it) + (share of `reject` at or above it).
    Scores at or above the cut pass. Ties go to the higher cut: a wrong accept is the worse error."""
    values = sorted(set(accept) | set(reject))
    cuts = [(a + b) / 2 for a, b in zip(values, values[1:])]
    cost = lambda t: sum(s < t for s in accept) / len(accept) + sum(s >= t for s in reject) / len(reject)  # noqa: E731
    return min(cuts, key=lambda t: (cost(t), -t))


def name_of(path: Path) -> str:
    text = str(path.relative_to(path.parents[1]))
    return path.parent.parent.parent.name + " " + path.name[-12:] if path.name.startswith("WhatsApp") else text


def main() -> None:
    data = Path(sys.argv[1])
    parts = split(data)
    embedder = SpeechBrainEmbedder(os.environ.get("MODEL_DIR", "/opt/model"))
    detector = antispoof.AasistDetector(os.environ.get("ANTISPOOF_MODEL_DIR", "/opt/antispoof"))
    prints = {p: average([embedder.embed(audio.prepare(as_wav(f)).speech) for f in parts["enrol"][p]]) for p in PEOPLE}

    def scores(path):
        wav = as_wav(path)
        try:
            prepared = audio.prepare(wav)
        except Exception as e:
            return wav, None, None, getattr(e, "code", type(e).__name__)
        fresh = embedder.embed(prepared.speech)
        return wav, detector.score(prepared.window), {p: cosine(v, fresh) for p, v in prints.items()}, ""

    print("## Split (fixed before scoring)")
    print("enrol:", {p: [f.name for f in fs] for p, fs in parts["enrol"].items()})
    for part in ("threshold", "test"):
        kinds = [(label, kind) for label, kind, _ in parts[part]]
        print(f"{part}: {len(kinds)} clips:", {k: kinds.count(k) for k in sorted(set(kinds))})

    print("\n## Threshold set\n| file | who | kind | score kavi | score loga | spoof score |\n|---|---|---|---|---|---|")
    genuine, impostor, real, fake = [], [], [], []
    for label, kind, path in parts["threshold"]:
        _, spoof, speaker, problem = scores(path)
        if problem:
            print(f"| {name_of(path)} | {label} | {kind} | not scored: {problem} | | |")
            continue
        print(f"| {name_of(path)} | {label} | {kind} | {speaker['kavi']:.3f} | {speaker['loga']:.3f} | {spoof:.4f} |")
        (real if kind == "real" else fake).append(spoof)
        if kind == "real":
            genuine += [s for p, s in speaker.items() if p == label]
            impostor.append(max(s for p, s in speaker.items() if p != label))
    speaker_threshold, spoof_threshold = pick(genuine, impostor), pick(real, fake)
    print(f"\nspeaker threshold {speaker_threshold:.4f}: own voice min {min(genuine):.3f}, other voices max {max(impostor):.3f} "
          f"({len(genuine)} own, {len(impostor)} other)")
    print(f"spoof threshold {spoof_threshold:.4f}: real {min(real):.4f}..{max(real):.4f}, clones {min(fake):.4f}..{max(fake):.4f} "
          f"({len(real)} real, {len(fake)} clones)")

    keys = generate_key_pair()
    customers = Customers.from_dict({"cust_a": {"token_sha256": sha256("t"), "consent_issuers": {ISSUER: {"keys": [public_jwk_of(keys["public_jwk"])]}}}})

    def consent(subject):
        now = int(time.time())
        return create_receipt({"iat": now, "exp": now + 86400, "action": "consent.record", "outcome": "done",
                               "detail": {"purpose": "speaker_verification", "customer_id": "cust_a", "subject_ref": subject}},
                              {"private_jwk": keys["private_jwk"], "kid": keys["kid"], "iss": ISSUER})

    results = {}
    for tag, t_speaker, t_spoof in (("chosen", speaker_threshold, spoof_threshold), ("defaults", Settings.threshold, Settings.antispoof_threshold)):
        app = create_app(make_settings(threshold=t_speaker, antispoof_threshold=t_spoof), embedder, customers=customers,
                         transit=FakeTransit("customer-cust_a"), store=MemoryStore(), detector=detector)
        with TestClient(app) as c:
            c.headers["Authorization"] = "Bearer t"
            for p in PEOPLE:
                clips = [("file", (f"{i}.wav", as_wav(f))) for i, f in enumerate(parts["enrol"][p])]
                r = c.post("/api/v1/enroll", files=clips, data={"speaker_id": p, "consent": consent(p)})
                assert r.status_code == 201, r.text
            receipts = json.dumps({p: consent(p) for p in PEOPLE})
            rows = []
            for label, kind, path in parts["test"]:
                wav, spoof, speaker, _ = scores(path) if tag == "chosen" else (as_wav(path), None, None, "")
                r = c.post("/api/v1/identify", files={"file": ("a.wav", wav)}, data={"consents": receipts})
                expected = "FAKE" if kind != "real" else label.upper() if label in PEOPLE else "NOT_MATCHED"
                rows.append((name_of(path), kind, label, expected, r.json().get("result", r.json().get("error")), speaker, spoof))
        results[tag] = rows

    print("\n## Test set, chosen thresholds\n| file | expected | actual | ok | score kavi | score loga | spoof score |\n|---|---|---|---|---|---|---|")
    for name, _, _, expected, actual, speaker, spoof in results["chosen"]:
        cells = f"{speaker['kavi']:.3f} | {speaker['loga']:.3f} | {spoof:.4f}" if speaker else "- | - | -"
        print(f"| {name} | {expected} | {actual} | {'yes' if actual == expected else 'NO'} | {cells} |")

    for tag, rows in results.items():
        def rate(title, chosen, good):
            hit = sum(good(r) for r in chosen)
            print(f"| {title} | " + (f"{hit}/{len(chosen)} = {100 * hit / len(chosen):.0f}% |" if chosen else "not measured (no clips) |"))

        named = [r for r in rows if r[1] == "real" and r[2] in PEOPLE]
        everyone = [r for r in rows if r[1] == "real"]
        print(f"\n## Test rates, {tag} thresholds\n| measure | result |\n|---|---|")
        rate("correct match (Kavi/Loga named correctly)", named, lambda r: r[4] == r[3])
        rate("wrong match (a real voice given a wrong name)", everyone, lambda r: r[4] in ("KAVI", "LOGA") and r[4] != r[3])
        rate("real other voices returned NOT_MATCHED", [r for r in everyone if r[2] == "other"], lambda r: r[4] == "NOT_MATCHED")
        rate("real voices wrongly marked FAKE", everyone, lambda r: r[4] == "FAKE")
        rate("AI clone catch", [r for r in rows if r[1] == "clone"], lambda r: r[4] == "FAKE")
        rate("AI clones returned as KAVI or LOGA", [r for r in rows if r[1] == "clone"], lambda r: r[4] in ("KAVI", "LOGA"))
        rate("replay catch", [r for r in rows if r[1] == "replay"], lambda r: r[4] == "FAKE")


if __name__ == "__main__":
    main()
