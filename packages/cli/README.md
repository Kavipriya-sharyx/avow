# @avowprotocol/cli

Command-line tool for [Avow](../../spec/avow-core-0.2.md): make keys, sign Agent Cards, Intents, Grants, Envelopes and Receipts, and verify them.

```sh
npx @avowprotocol/cli --help

avow keygen --iss avow:clinic.example:org:clinic          # clinic.private.jwk.json + clinic.public.jwk.json
avow grant create --key clinic.private.jwk.json --payload grant.json --out grant.jwt
avow verify grant.jwt --jwks clinic.public.jwk.json      # or no --jwks: fetched from /.well-known/avow/jwks.json
avow grant verify-chain chain.json --card scheduler-card.jwt
avow chain verify receipts.txt --card mira-card.jwt
avow tool hash tool.json                                  # description_hash for a card's tools list
avow tool check tool.json --card crm-tools.jwt --server https://mcp.example/crm
avow hash grant.jwt

# verify codes for calls (CLI 0.3.0+): sign + register an intent in one step, valid for --minutes (max 7 days)
avow code new --key mira.private.jwk.json --to +447700900123 --purpose appointment --minutes 30
avow code history --key mira.private.jwk.json             # your agent's codes: status, checks, reports (private)
```

`code new` and `code history` talk to https://avowprotocol.dev unless you pass `--registry <url>`.
An expired code is never renewed: run `code new` again for the next call. For demos, use the permanent demo code `000000`.

Exit codes: `0` valid, `1` invalid or failed, `2` usage error. Add `--json` for machine-readable output.

Apache-2.0
