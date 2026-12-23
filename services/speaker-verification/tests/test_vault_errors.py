"""What the client sees, and what the team's log says, when Vault refuses to unwrap a data key.

The messages are the ones a real Vault 1.18 gives (checked against a throwaway dev Vault).
"""

import logging

import hvac
import pytest

from app.errors import ServiceError
from app.vault import HvacTransit

WRONG_KEY = "cipher: message authentication failed"
MALFORMED = ["invalid ciphertext: no prefix", "invalid ciphertext: could not decode base64", "invalid ciphertext length",
             "invalid ciphertext: version is too new", "missing ciphertext to decrypt"]
SECRET_LOOKING = "vault:v1:SECRET-CIPHERTEXT-MUST-NOT-BE-LOGGED"


def failing_transit(monkeypatch, message):
    t = HvacTransit("http://vault.invalid:8200", token="a-token-that-must-not-be-logged")  # nothing connects here

    def refuse(**_):
        raise hvac.exceptions.InvalidRequest(message)

    monkeypatch.setattr(t._client.secrets.transit, "decrypt_data", refuse)
    return t


def decrypt_and_capture(t, caplog):
    log = logging.getLogger("speaker")
    log.propagate = True
    try:
        with caplog.at_level(logging.DEBUG), pytest.raises(ServiceError) as e:
            t.decrypt("customer-cust_a", SECRET_LOOKING)
    finally:
        log.propagate = False
    return e.value, caplog.text


def test_wrong_customer_key_is_403_and_logged_as_wrong_key(monkeypatch, caplog):
    error, text = decrypt_and_capture(failing_transit(monkeypatch, WRONG_KEY), caplog)
    assert (error.status, error.code) == (403, "decryption_failed") and error.detail
    assert "reason=wrong_key" in text


@pytest.mark.parametrize("message", MALFORMED)
def test_malformed_data_key_is_403_and_logged_as_malformed(monkeypatch, caplog, message):
    error, text = decrypt_and_capture(failing_transit(monkeypatch, message), caplog)
    assert (error.status, error.code) == (403, "decryption_failed") and error.detail
    assert "reason=malformed_data_key" in text


def test_the_client_cannot_tell_the_two_apart(monkeypatch, caplog):
    wrong, _ = decrypt_and_capture(failing_transit(monkeypatch, WRONG_KEY), caplog)
    malformed, _ = decrypt_and_capture(failing_transit(monkeypatch, MALFORMED[0]), caplog)
    assert (wrong.status, wrong.code, wrong.detail) == (malformed.status, malformed.code, malformed.detail)


def test_an_unknown_vault_complaint_is_still_403_and_logged_as_other(monkeypatch, caplog):
    error, text = decrypt_and_capture(failing_transit(monkeypatch, "something new from a later Vault"), caplog)
    assert error.status == 403 and "reason=other_invalid_request" in text


def test_the_log_holds_no_ciphertext_token_or_vault_text(monkeypatch, caplog):
    _, text = decrypt_and_capture(failing_transit(monkeypatch, WRONG_KEY), caplog)
    for needle in (SECRET_LOOKING, "SECRET-CIPHERTEXT", "a-token-that-must-not-be-logged", WRONG_KEY, "vault.invalid"):
        assert needle not in text


def test_a_deleted_key_is_still_503_key_missing_and_not_logged_as_a_refusal(monkeypatch, caplog):
    error, text = decrypt_and_capture(failing_transit(monkeypatch, "encryption key not found"), caplog)
    assert (error.status, error.code) == (503, "key_missing")
    assert "vault refused" not in text
