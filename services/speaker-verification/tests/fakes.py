"""A stand-in for Vault Transit that really encrypts: each key name has its own secret."""

from __future__ import annotations

import base64
import os
from typing import Dict, List

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.errors import ServiceError
from app.vault import DataKey


class FakeTransit:
    def __init__(self, *keys: str):
        self.keys: Dict[str, bytes] = {k: AESGCM.generate_key(256) for k in keys}
        self.down = False
        self.issued: List[bytearray] = []  # every plaintext data key handed out, to check they get wiped
        self.calls: List[str] = []

    def _up(self, key: str) -> bytes:
        if self.down:
            raise ServiceError(503, "vault_unavailable", "the key service is not reachable")
        if key not in self.keys:
            raise ServiceError(503, "key_missing", "the customer's encryption key does not exist")
        return self.keys[key]

    def check(self, key: str) -> None:
        self.calls.append("check")
        self._up(key)

    def datakey(self, key: str) -> DataKey:
        self.calls.append("datakey")
        secret = self._up(key)
        plain = bytearray(os.urandom(32))
        self.issued.append(plain)
        nonce = os.urandom(12)
        wrapped = "vault:v1:" + base64.b64encode(nonce + AESGCM(secret).encrypt(nonce, bytes(plain), key.encode())).decode()
        return DataKey(plain, wrapped)

    def decrypt(self, key: str, wrapped: str) -> bytearray:
        self.calls.append("decrypt")
        secret = self._up(key)
        raw = base64.b64decode(wrapped.removeprefix("vault:v1:"))
        try:
            return bytearray(AESGCM(secret).decrypt(raw[:12], raw[12:], key.encode()))
        except InvalidTag:
            raise ServiceError(403, "decryption_failed", "the key service could not unwrap the data key") from None

    def rewrap(self, key: str, wrapped: str) -> str:
        plain = self.decrypt(key, wrapped)
        nonce = os.urandom(12)
        return "vault:v1:" + base64.b64encode(nonce + AESGCM(self.keys[key]).encrypt(nonce, bytes(plain), key.encode())).decode()

    def create_key(self, key: str) -> None:
        self.keys[key] = AESGCM.generate_key(256)

    def delete_key(self, key: str) -> bool:
        if self.down:
            raise ServiceError(503, "vault_unavailable", "the key service is not reachable")
        return self.keys.pop(key, None) is not None


class FakeTranscriber:
    """Says whatever the test puts in `text`. It is handed the audio only, never the expected digits."""

    def __init__(self):
        self.text = None
        self.error = None
        self.heard: List[int] = []  # number of samples of each recording it was given

    def transcribe(self, wav):
        self.heard.append(len(wav))
        if self.error:
            raise self.error
        return self.text


class FakeDetector:
    """Calls every recording real unless a test sets `value` or `error`."""

    def __init__(self):
        self.value = 0.99
        self.error = None
        self.heard: List[int] = []

    def score(self, wav):
        self.heard.append(len(wav))
        if self.error:
            raise self.error
        return self.value
