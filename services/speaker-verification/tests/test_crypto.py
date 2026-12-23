import numpy as np
import pytest

from app import crypto
from app.crypto import CryptoError, Sealed, aad, open_, seal
from app.errors import ServiceError


@pytest.fixture
def vec():
    v = np.random.default_rng(7).normal(size=192).astype("<f4")
    return v / np.linalg.norm(v)


CTX = aad("cust_a", "rec1", "jti1", "rev1")


def test_round_trip(transit, vec):
    sealed = seal(transit, "cust_a", CTX, vec)
    assert np.array_equal(open_(transit, "cust_a", CTX, sealed), vec)


def test_what_is_kept_hides_the_embedding(transit, vec):
    sealed = seal(transit, "cust_a", CTX, vec)
    plain = vec.tobytes()
    assert plain[:32] not in sealed.ciphertext and len(sealed.nonce) == 12
    assert sealed.wrapped_key.startswith("vault:v1:")
    assert len(sealed.ciphertext) == len(plain) + 16  # the GCM tag


def test_plaintext_data_key_is_wiped(transit, vec):
    seal(transit, "cust_a", CTX, vec)
    assert transit.issued and all(not any(k) for k in transit.issued)


def test_every_record_gets_a_new_key_and_nonce(transit, vec):
    a, b = seal(transit, "cust_a", CTX, vec), seal(transit, "cust_a", CTX, vec)
    assert a.nonce != b.nonce and a.ciphertext != b.ciphertext and a.wrapped_key != b.wrapped_key


def test_other_customers_key_cannot_open_it(transit, vec):
    sealed = seal(transit, "cust_a", CTX, vec)
    with pytest.raises(ServiceError) as e:
        open_(transit, "cust_b", CTX, sealed)
    assert e.value.status == 403 and e.value.code == "decryption_failed" and e.value.detail


def test_it_does_not_open_in_another_record_or_after_tampering(transit, vec):
    sealed = seal(transit, "cust_a", CTX, vec)
    with pytest.raises(CryptoError):
        open_(transit, "cust_a", aad("cust_a", "rec2", "jti1", "rev1"), sealed)      # moved to another record
    with pytest.raises(CryptoError):
        open_(transit, "cust_a", aad("cust_a", "rec1", "jti1", "rev2"), sealed)      # another model revision
    flipped = bytes([sealed.ciphertext[0] ^ 1]) + sealed.ciphertext[1:]
    with pytest.raises(CryptoError):
        open_(transit, "cust_a", CTX, Sealed(flipped, sealed.nonce, sealed.wrapped_key))


def test_open_or_503_hides_the_reason(transit, vec):
    sealed = seal(transit, "cust_a", CTX, vec)
    with pytest.raises(ServiceError) as e:
        crypto.open_or_503(transit, "cust_a", aad("x", "y", "z", "w"), sealed)
    assert e.value.status == 500 and e.value.code == "decryption_failed"


def test_deleting_the_customers_key_shreds_everything(transit, vec):
    sealed = seal(transit, "cust_a", CTX, vec)
    assert transit.delete_key("customer-cust_a") is True
    with pytest.raises(ServiceError) as e:
        open_(transit, "cust_a", CTX, sealed)
    assert e.value.code == "key_missing"
