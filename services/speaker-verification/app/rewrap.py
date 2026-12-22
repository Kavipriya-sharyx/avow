"""Key rotation, step 2: re-wrap every stored data key under the customer's newest Vault key version.

    1. (admin)   python scripts/vault_init.py rotate cust_acme        a new version of the customer's key
    2. (service) docker compose run --rm speaker-verification python -m app.rewrap cust_acme

Vault does the re-wrapping: the data keys are never exposed and no embedding is decrypted.
Once every record is re-wrapped, an admin can raise the key's min_decryption_version to retire the old version.
"""

from __future__ import annotations

import sys

from .config import Settings
from .store import PostgresStore, Store
from .vault import Transit, key_name


def rewrap_customer(transit: Transit, store: Store, customer_id: str) -> int:
    count = 0
    for record_id, wrapped in store.wrapped_keys(customer_id):
        store.set_wrapped_key(record_id, transit.rewrap(key_name(customer_id), wrapped))
        count += 1
    return count


def main(argv=None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) != 1:
        print("usage: python -m app.rewrap <customer_id>", file=sys.stderr)
        return 2
    s = Settings.from_env()
    from .vault import from_settings  # noqa: PLC0415

    transit = from_settings(s)
    if transit is None or not s.database_url:
        print("VAULT_ADDR and DATABASE_URL must be set", file=sys.stderr)
        return 2
    print(f"re-wrapped {rewrap_customer(transit, PostgresStore(s.database_url), args[0])} data keys")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
