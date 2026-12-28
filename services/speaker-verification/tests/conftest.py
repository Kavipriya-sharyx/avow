import hashlib
import time

import pytest
from avow import create_receipt, generate_key_pair, public_jwk_of
from fastapi.testclient import TestClient

from app.config import Settings
from app.customers import Customers
from app.main import create_app
from app.store import MemoryStore
from fakes import FakeDetector, FakeTranscriber, FakeTransit
from synth import FakeEmbedder

ISSUER = "avow:voiceops.example:org:voiceops"
ROGUE_ISSUER = "avow:rogue.example:org:rogue"
TOKEN_A, TOKEN_B, ADMIN_TOKEN = "token-a", "token-b", "admin-token"
AUTH_A = {"Authorization": f"Bearer {TOKEN_A}"}
AUTH_B = {"Authorization": f"Bearer {TOKEN_B}"}
AUTH_ADMIN = {"Authorization": f"Bearer {ADMIN_TOKEN}"}


def sha256(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


@pytest.fixture(scope="session")
def issuer_key():
    return generate_key_pair()


@pytest.fixture(scope="session")
def rogue_key():
    return generate_key_pair()


@pytest.fixture
def mint(issuer_key, rogue_key):
    """mint("staff_01") -> a consent receipt for customer cust_a. Keyword arguments break one thing at a time."""

    def make(subject, customer="cust_a", *, purpose="speaker_verification", action="consent.record", outcome="done",
             iat=None, exp="default", signer="issuer", detail=None, iss=None):
        kp = issuer_key if signer == "issuer" else rogue_key
        iat = int(time.time()) if iat is None else iat
        payload = {"iat": iat, "action": action, "outcome": outcome,
                   "detail": detail if detail is not None else {"purpose": purpose, "customer_id": customer, "subject_ref": subject}}
        if exp == "default":
            payload["exp"] = iat + 30 * 86400
        elif exp is not None:
            payload["exp"] = exp
        who = iss or (ISSUER if signer == "issuer" else ROGUE_ISSUER)
        return create_receipt(payload, {"private_jwk": kp["private_jwk"], "kid": kp["kid"], "iss": who})

    return make


@pytest.fixture
def customers(issuer_key):
    trusted = {ISSUER: {"keys": [public_jwk_of(issuer_key["public_jwk"])]}}
    return Customers.from_dict({
        "cust_a": {"token_sha256": sha256(TOKEN_A), "consent_issuers": trusted},
        "cust_b": {"token_sha256": sha256(TOKEN_B), "consent_issuers": trusted},
    })


def make_settings(**changes) -> Settings:
    values = {"admin_token_sha256": sha256(ADMIN_TOKEN), "require_ram_temp": False}
    values.update(changes)
    return Settings(**values)


@pytest.fixture
def transit():
    return FakeTransit("customer-cust_a", "customer-cust_b")


@pytest.fixture
def db():
    return MemoryStore()


@pytest.fixture
def asr():
    return FakeTranscriber()


@pytest.fixture
def spoof():
    return FakeDetector()


@pytest.fixture
def make_app(customers, transit, db, asr, spoof):
    def build(**settings):
        return create_app(make_settings(**settings), FakeEmbedder(), customers=customers, transit=transit, store=db, shredder=transit, transcriber=asr, detector=spoof)

    return build


@pytest.fixture
def client(make_app, asr, spoof):
    with TestClient(make_app()) as c:
        c.headers.update(AUTH_A)
        c.asr = asr
        c.spoof = spoof
        yield c


def answer_challenge(client, mint, speaker="staff_01", headers=None):
    """Asks for a challenge and makes the fake ASR hear its digits. Returns the challenge_id, or "" if none was given."""
    res = client.post("/api/v1/challenge", headers=headers or {}, data={"speaker_id": speaker, "consent": mint(speaker)})
    if res.status_code != 201:
        return ""
    client.asr.text = "My verification code is " + " ".join(res.json()["digits"])
    return res.json()["challenge_id"]
