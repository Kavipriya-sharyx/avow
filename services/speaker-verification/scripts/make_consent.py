"""Records consent as an Avow receipt. Needs the Avow Python SDK:  pip install avowprotocol

    python scripts/make_consent.py keygen --iss avow:acme.example:org:acme --out data/issuer.private.jwk.json
    python scripts/make_consent.py mint   --signer data/issuer.private.jwk.json --customer cust_acme \
                                          --subject staff_01 --days 90 --statement data/consent_staff_01.txt

keygen   makes the issuer's signing key. Keep the private file secret; put the printed public JWK set
         into the customer's "consent_issuers" in customers.json.
customer writes data/customers.json for one customer (its API token hash and the issuer's public key) and
         prints the API token once. Use it for a quick local setup: the token is the "Bearer" token of that customer.
mint     signs a consent receipt (action consent.record) for one speaker. Run it only after the person has
         actually agreed. --statement is the text they agreed to: only its SHA-256 goes into the receipt.
         Prints the receipt: give it to enroll / verify / compare, or put it into consents.json for a batch.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
from pathlib import Path


def main() -> None:
    try:
        from avow import create_receipt, generate_key_pair, public_jwk_of
    except ImportError:
        sys.exit("pip install avowprotocol")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    k = sub.add_parser("keygen")
    k.add_argument("--iss", required=True, help="the issuer's Avow ID, e.g. avow:acme.example:org:acme")
    k.add_argument("--out", type=Path, required=True)
    c = sub.add_parser("customer")
    c.add_argument("--signer", type=Path, required=True)
    c.add_argument("--customer", required=True)
    c.add_argument("--out", type=Path, default=Path("data/customers.json"))
    m = sub.add_parser("mint")
    m.add_argument("--signer", type=Path, required=True)
    m.add_argument("--customer", required=True)
    m.add_argument("--subject", required=True, help="the speaker's pseudonym, e.g. staff_01")
    m.add_argument("--days", type=int, default=90)
    m.add_argument("--statement", type=Path, help="the consent text the person agreed to")
    args = ap.parse_args()

    if args.cmd == "keygen":
        if args.out.exists():
            sys.exit(f"{args.out} exists: not overwriting a signing key")
        pair = generate_key_pair()
        args.out.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(args.out, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump({"iss": args.iss, "kid": pair["kid"], "private_jwk": pair["private_jwk"]}, f)
        print(f"private signing key written to {args.out} (keep it secret)")
        print("add this to the customer's consent_issuers in customers.json:")
        print(json.dumps({args.iss: {"keys": [public_jwk_of(pair["public_jwk"])]}}, indent=2))
        return

    signer = json.loads(args.signer.read_text())
    if args.cmd == "customer":
        import secrets
        token = secrets.token_urlsafe(32)
        entry = {"token_sha256": hashlib.sha256(token.encode()).hexdigest(),
                 "consent_issuers": {signer["iss"]: {"keys": [public_jwk_of(signer["private_jwk"])]}}}
        existing = json.loads(args.out.read_text()) if args.out.exists() and args.out.read_text().strip() else {}
        existing[args.customer] = entry
        args.out.write_text(json.dumps(existing, indent=2))
        print(f"{args.out} written for {args.customer}")
        print("API token (shown once, keep it private):")
        print(token)
        return
    now = int(time.time())
    receipt = {"iat": now, "exp": now + args.days * 86400, "action": "consent.record", "outcome": "done",
               "detail": {"purpose": "speaker_verification", "customer_id": args.customer, "subject_ref": args.subject}}
    if args.statement:
        receipt["evidence"] = [{"type": "consent_statement", "hash": "sha256:" + hashlib.sha256(args.statement.read_bytes()).hexdigest()}]
    print(create_receipt(receipt, signer))


if __name__ == "__main__":
    main()
