"""HashiCorp Vault Transit: one key per customer. The master keys never leave Vault.

Every failure becomes a 503 {error, detail}: the caller is refused and nothing is stored.
"""

from __future__ import annotations

import base64
import logging
from dataclasses import dataclass
from typing import Callable, Optional, Protocol, TypeVar

from .errors import ServiceError

log = logging.getLogger("speaker")
T = TypeVar("T")


def key_name(customer_id: str) -> str:
    return f"customer-{customer_id}"


@dataclass
class DataKey:
    plaintext: bytearray  # a fresh 256-bit key: use it once, then wipe it
    wrapped: str          # the same key encrypted by the customer's Vault key ("vault:v1:...")


class Transit(Protocol):
    def check(self, key: str) -> None:
        """Raises ServiceError unless Vault is reachable and the key exists."""

    def datakey(self, key: str) -> DataKey: ...

    def decrypt(self, key: str, wrapped: str) -> bytearray: ...

    def rewrap(self, key: str, wrapped: str) -> str: ...

    def create_key(self, key: str) -> None: ...

    def delete_key(self, key: str) -> bool:
        """Crypto-shredding: after this, nothing wrapped by the key can ever be opened."""


def _unavailable(detail: str = "the key service is not reachable") -> ServiceError:
    return ServiceError(503, "vault_unavailable", detail)


def _invalid_request_reason(message: str) -> str:
    """Tells a data key made by another customer's key from a damaged one, for the internal log only."""
    if "message authentication failed" in message:
        return "wrong_key"                    # a well-formed data key that this customer's key did not make
    if "invalid ciphertext" in message or "missing ciphertext" in message:
        return "malformed_data_key"           # not a Vault ciphertext at all (no prefix, bad base64, wrong length or version)
    return "other_invalid_request"


class HvacTransit:
    """Uses the hvac library. Authenticates with a token, or with an AppRole (role id + secret id)."""

    def __init__(self, addr: str, *, token: str = "", role_id: str = "", secret_id: str = "", mount: str = "transit", timeout: float = 5.0):
        import hvac  # noqa: PLC0415 - not needed by tests that use a fake

        self._hvac = hvac
        self._mount = mount
        self._role = (role_id, secret_id)
        self._client = hvac.Client(url=addr, token=token or None, timeout=timeout)

    def _login(self) -> None:
        role_id, secret_id = self._role
        if role_id and secret_id:
            self._client.auth.approle.login(role_id=role_id, secret_id=secret_id)

    def _call(self, fn: Callable[[], T]) -> T:
        ex = self._hvac.exceptions
        for attempt in (1, 2):
            try:
                if not self._client.token:
                    self._login()
                return fn()
            except ex.InvalidPath:
                raise ServiceError(503, "key_missing", "the customer's encryption key does not exist") from None
            except (ex.Forbidden, ex.Unauthorized):
                if attempt == 1 and self._role[0]:
                    self._client.token = None  # the AppRole token may have expired: log in again once
                    continue
                raise _unavailable("the key service refused this service's credentials") from None
            except ex.InvalidRequest as e:
                message = str(e).lower()
                if "key not found" in message:               # Vault answers 400, not 404, for a deleted key
                    raise ServiceError(503, "key_missing", "the customer's encryption key does not exist") from None
                # The caller always gets the same 403. The team gets the reason: a fixed word, never Vault's text, a key or a ciphertext.
                log.warning("vault refused a request reason=%s", _invalid_request_reason(message))
                raise ServiceError(403, "decryption_failed", "the key service could not unwrap the data key") from None
            except Exception:
                raise _unavailable() from None
        raise _unavailable()

    def check(self, key: str) -> None:
        self._call(lambda: self._client.secrets.transit.read_key(name=key, mount_point=self._mount))

    def datakey(self, key: str) -> DataKey:
        r = self._call(lambda: self._client.secrets.transit.generate_data_key(name=key, key_type="plaintext", bits=256, mount_point=self._mount))
        return DataKey(bytearray(base64.b64decode(r["data"]["plaintext"])), r["data"]["ciphertext"])

    def decrypt(self, key: str, wrapped: str) -> bytearray:
        r = self._call(lambda: self._client.secrets.transit.decrypt_data(name=key, ciphertext=wrapped, mount_point=self._mount))
        return bytearray(base64.b64decode(r["data"]["plaintext"]))

    def rewrap(self, key: str, wrapped: str) -> str:
        r = self._call(lambda: self._client.secrets.transit.rewrap_data(name=key, ciphertext=wrapped, mount_point=self._mount))
        return r["data"]["ciphertext"]

    def create_key(self, key: str) -> None:
        self._call(lambda: self._client.secrets.transit.create_key(name=key, key_type="aes256-gcm96", mount_point=self._mount))

    def delete_key(self, key: str) -> bool:
        try:
            self._call(lambda: self._client.secrets.transit.update_key_configuration(name=key, deletion_allowed=True, mount_point=self._mount))
            self._call(lambda: self._client.secrets.transit.delete_key(name=key, mount_point=self._mount))
            return True
        except ServiceError as e:
            if e.code == "key_missing":
                return False
            raise


def from_settings(s) -> Optional[HvacTransit]:
    if not s.vault_addr:
        return None
    return HvacTransit(s.vault_addr, token=s.vault_token, role_id=s.vault_role_id, secret_id=s.vault_secret_id, mount=s.vault_mount, timeout=s.vault_timeout)


def shredder_from_settings(s) -> Optional[HvacTransit]:
    """A second client with its own token: the everyday token cannot delete keys."""
    if not (s.vault_addr and s.vault_shred_token):
        return None
    return HvacTransit(s.vault_addr, token=s.vault_shred_token, mount=s.vault_mount, timeout=s.vault_timeout)
