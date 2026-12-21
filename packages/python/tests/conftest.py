from __future__ import annotations

import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
CONFORMANCE = ROOT / "conformance"


def load_vectors(name: str) -> dict:
    return json.loads((CONFORMANCE / "vectors" / name).read_text("utf-8"))


def load_domains() -> dict:
    """What https://<domain>/.well-known/avow/jwks.json serves, for each test domain."""
    return {
        p.stem: json.loads(p.read_text("utf-8")) for p in sorted((CONFORMANCE / "keys" / "jwks").glob("*.json"))
    }


def load_key(name: str) -> dict:
    return json.loads((CONFORMANCE / "keys" / f"{name}.private.jwk.json").read_text("utf-8"))


@pytest.fixture(scope="session")
def repo_root() -> Path:
    return ROOT
