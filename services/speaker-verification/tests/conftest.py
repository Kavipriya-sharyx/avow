import hashlib

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from synth import FakeEmbedder

TOKEN = "test-token"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


def make_settings(tmp_path, **changes) -> Settings:
    values = {"token_sha256": hashlib.sha256(TOKEN.encode()).hexdigest(), "tmp_dir": str(tmp_path)}
    values.update(changes)
    return Settings(**values)


@pytest.fixture
def uploads(tmp_path):
    """The service's temp folder for this test."""
    folder = tmp_path / "uploads"
    folder.mkdir()
    return folder


@pytest.fixture
def client(uploads):
    with TestClient(create_app(make_settings(uploads), FakeEmbedder())) as c:
        c.headers.update(AUTH)
        yield c
