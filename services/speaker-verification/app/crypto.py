"""Envelope encryption of one embedding.

seal():  ask Vault for a fresh data key -> encrypt with AES-256-GCM and a fresh random nonce ->
         wipe the plaintext key -> return only ciphertext, nonce and the wrapped (locked) key.
open_():  ask Vault to unlock the wrapped key with the customer's key -> decrypt -> wipe the key.

The "additional data" (AAD) ties a ciphertext to its customer, record, consent and model, so it
cannot be copied into another record or customer and still open.

Honest limit: Python cannot guarantee that every copy of a key is erased from memory. The key
lives for milliseconds, and the container has no swap and no core dumps.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

import numpy as np
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from .errors import ServiceError
from .model import EMBEDDING_DIM
from .vault import Transit, key_name

NONCE_BYTES = 12


@dataclass(frozen=True)
class Sealed:
    ciphertext: bytes
    nonce: bytes
    wrapped_key: str


class CryptoError(Exception):
    pass


def aad(customer_id: str, record_id: str, consent_jti: str, model_revision: str) -> bytes:
    return f"avow-voiceprint/v1|{customer_id}|{record_id}|{consent_jti}|{model_revision}".encode()


def _wipe(key: bytearray) -> None:
    for i in range(len(key)):
        key[i] = 0


def seal(transit: Transit, customer_id: str, context: bytes, embedding: np.ndarray) -> Sealed:
    plain = np.asarray(embedding, dtype="<f4")
    if plain.shape != (EMBEDDING_DIM,):
        raise ValueError("an embedding has 192 numbers")
    data_key = transit.datakey(key_name(customer_id))
    try:
        nonce = os.urandom(NONCE_BYTES)
        ciphertext = AESGCM(bytes(data_key.plaintext)).encrypt(nonce, plain.tobytes(), context)
    finally:
        _wipe(data_key.plaintext)
    return Sealed(ciphertext, nonce, data_key.wrapped)


def open_(transit: Transit, customer_id: str, context: bytes, sealed: Sealed) -> np.ndarray:
    data_key = transit.decrypt(key_name(customer_id), sealed.wrapped_key)
    try:
        plain = AESGCM(bytes(data_key)).decrypt(sealed.nonce, sealed.ciphertext, context)
    except InvalidTag:
        raise CryptoError("the record does not open with this customer's key and context") from None
    finally:
        _wipe(data_key)
    return np.frombuffer(plain, dtype="<f4").copy()


def open_or_503(transit: Transit, customer_id: str, context: bytes, sealed: Sealed) -> np.ndarray:
    try:
        return open_(transit, customer_id, context, sealed)
    except CryptoError:
        raise ServiceError(500, "decryption_failed", "the stored voiceprint could not be opened") from None
