"""Sets up Vault Transit for the speaker service. Standard library only.

    VAULT_ROOT_TOKEN=... python scripts/vault_init.py init cust_acme cust_beta [--approle]
    VAULT_ROOT_TOKEN=... python scripts/vault_init.py rotate cust_acme

init     enables the transit engine, creates one key per customer (customer-<id>, AES-256-GCM),
         writes two policies and prints two tokens (and, with --approle, an AppRole):
           service token : may create data keys and unwrap them for customer keys, nothing else
           shred token   : may only change and delete customer keys (crypto-shredding); keep it out of the everyday config
rotate   adds a new version to a customer's key. Then run:  python -m app.rewrap <customer_id>

Use the dev-mode Vault from docker-compose only for development. Run this with a short-lived admin token
and never put the root token in the service's environment.
"""

from __future__ import annotations

import argparse
import http.client
import json
import os
import sys
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit

SERVICE_POLICY = """
path "transit/keys/customer-*"               { capabilities = ["read"] }
path "transit/datakey/plaintext/customer-*"  { capabilities = ["update"] }
path "transit/decrypt/customer-*"            { capabilities = ["update"] }
path "transit/rewrap/customer-*"             { capabilities = ["update"] }
"""
SHRED_POLICY = """
path "transit/keys/customer-*"               { capabilities = ["update", "delete"] }
"""


def vault(addr: str, token: str, method: str, path: str, body=None, allow=()):
    req = urllib.request.Request(f"{addr}/v1/{path}", method=method, headers={"X-Vault-Token": token, "Content-Type": "application/json"},
                                 data=None if body is None else json.dumps(body).encode())
    # A container that has just started may accept the connection and drop it: wait up to ~30 s.
    for attempt in range(15):
        try:
            with urllib.request.urlopen(req, timeout=10) as res:
                raw = res.read()
                return json.loads(raw) if raw else {}
        except urllib.error.HTTPError as e:
            text = e.read().decode(errors="replace")
            if any(a in text for a in allow):
                return {}
            sys.exit(f"Vault {method} {path} failed: {e.code} {text[:300]}")
        except (urllib.error.URLError, ConnectionError, http.client.HTTPException) as e:
            if attempt == 14:
                sys.exit(f"cannot reach Vault at {addr}: {getattr(e, 'reason', e)}")
            time.sleep(2)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("action", choices=["init", "rotate"])
    ap.add_argument("customers", nargs="+")
    ap.add_argument("--addr", default=os.environ.get("VAULT_ADDR", "http://127.0.0.1:8200"))
    ap.add_argument("--approle", action="store_true", help="also create an AppRole for the service")
    args = ap.parse_args()
    token = os.environ.get("VAULT_ROOT_TOKEN", "")
    if not token:
        sys.exit("Set VAULT_ROOT_TOKEN to an admin token for this run.")
    if urlsplit(args.addr).scheme != "https" and urlsplit(args.addr).hostname not in ("127.0.0.1", "localhost", "::1"):
        sys.exit("Refusing to send an admin token over plain HTTP to another machine.")
    addr = args.addr.rstrip("/")

    if args.action == "rotate":
        for c in args.customers:
            vault(addr, token, "POST", f"transit/keys/customer-{c}/rotate")
            print(f"rotated customer-{c}")
        return

    vault(addr, token, "POST", "sys/mounts/transit", {"type": "transit"}, allow=("existing mount",  "already in use"))
    for c in args.customers:
        vault(addr, token, "POST", f"transit/keys/customer-{c}", {"type": "aes256-gcm96"})
        print(f"key customer-{c} ready")
    vault(addr, token, "PUT", "sys/policies/acl/speaker-verification", {"policy": SERVICE_POLICY})
    vault(addr, token, "PUT", "sys/policies/acl/speaker-verification-shred", {"policy": SHRED_POLICY})
    service = vault(addr, token, "POST", "auth/token/create", {"policies": ["speaker-verification"], "ttl": "720h", "renewable": False, "display_name": "speaker-service"})
    shred = vault(addr, token, "POST", "auth/token/create", {"policies": ["speaker-verification-shred"], "ttl": "720h", "renewable": False, "display_name": "speaker-shred"})
    print(f"SPEAKER_VAULT_TOKEN={service['auth']['client_token']}")
    print(f"SPEAKER_VAULT_SHRED_TOKEN={shred['auth']['client_token']}")
    if args.approle:
        vault(addr, token, "POST", "sys/auth/approle", {"type": "approle"}, allow=("already in use",))
        vault(addr, token, "POST", "auth/approle/role/speaker-verification", {"token_policies": ["speaker-verification"], "token_ttl": "1h", "token_max_ttl": "4h"})
        role = vault(addr, token, "GET", "auth/approle/role/speaker-verification/role-id")["data"]["role_id"]
        secret = vault(addr, token, "POST", "auth/approle/role/speaker-verification/secret-id")["data"]["secret_id"]
        print(f"VAULT_ROLE_ID={role}")
        print(f"VAULT_SECRET_ID={secret}")


if __name__ == "__main__":
    main()
