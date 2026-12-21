# avowprotocol (Python)

Python SDK for the [Avow](https://avowprotocol.dev) trust protocol: Agent Cards, Intents,
Grants, Envelopes and Receipts, signed as compact JWS with Ed25519. It is a port of the
TypeScript reference SDK (`@avowprotocol/sdk`) with the same behaviour and error codes,
in snake_case and synchronous.

```sh
pip install avowprotocol            # import name: avow
pip install "avowprotocol[playwright]"   # with the browser guard extra
```

Requires Python 3.9+ and `cryptography`.

## Quickstart

```python
import avow

def signer(iss):
    k = avow.generate_key_pair()          # kid = RFC 7638 thumbprint
    return {"private_jwk": k["private_jwk"], "public_jwk": k["public_jwk"], "kid": k["kid"], "iss": iss}

operator = signer("avow:ops.example:org:ops")
principal = signer("avow:clinic.example:org:clinic")
agent = signer("avow:ops.example:agent:mira")

# The operator signs the agent's card; the agent's keys are published in it.
card = avow.create_card({
    "sub": agent["iss"], "kind": "agent", "name": "Mira", "ai": True,
    "principal": {"id": principal["iss"]},
    "channels": [{"type": "voice"}],
    "purposes": ["appointment"], "max_scopes": ["message.send", "booking.*"],
    "keys": {"keys": [agent["public_jwk"]]},
}, operator)

# The principal grants the agent permission.
grant = avow.create_grant({
    "exp": avow.encoding.now_seconds() + 86400, "sub": agent["iss"], "scopes": ["message.send"],
    "limits": {"countries": ["IN"], "hours": {"tz": "Asia/Kolkata", "from": "09:00", "to": "21:00"}},
}, principal)

# The agent states its intent and signs the message envelope.
to = {"type": "tel", "value": "+919876543210"}
intent = avow.create_intent({"to": to, "purpose": "appointment", "channel": "voice", "grant": grant}, agent)
body = "Your appointment is at 10:00."
envelope = avow.create_envelope({"to": to, "intent": intent, "grant": grant,
                                 "action": "message.send", "body": body}, agent)

# The receiver checks everything (keys from /.well-known, or pinned with static_resolver).
resolve_key = avow.static_resolver({"ops.example": [operator["public_jwk"]],
                                    "clinic.example": [principal["public_jwk"]]})
# resolve_key = avow.well_known_resolver()   # https://<domain>/.well-known/avow/jwks.json
seen = avow.memory_replay_store()
result = avow.check_action(envelope, intent, [grant], card, resolve_key, body=body, seen=seen)
print(result.ok, result.status, result.code)

# Single objects
payload = avow.verify(grant, resolve_key, expect_typ=avow.TYP["grant"])["payload"]

# Receipts form a hash chain per log
r1 = avow.create_receipt({"action": "message.send", "outcome": "done", "envelope": envelope}, operator)
r2 = avow.create_receipt({"action": "message.send", "outcome": "done"}, operator, r1)
print(avow.verify_receipt_chain([r1, r2], resolve_key).head)
```

Errors are raised as `avow.AvowError` with a stable `.code` (`expired`, `bad_signature`,
`scope_denied`, ...). `check_action`, `verify_grant_chain`, `verify_receipt_chain`,
`check_tool` and `try_verify` return results instead of raising. For HTTP, use
`avow_headers` / `verify_http_request` (headers `Avow-Envelope`, `Avow-Intent`, `Avow-Grant`).

Key resolvers are plain callables `(iss, kid) -> public JWK | None`. Network resolvers
(`well_known_resolver`, `well_known_revocations`, `well_known_card_resolver`) use urllib
by default and accept a `fetch(url, headers) -> (status, body_bytes)` callable.

## Guard for agents that use browsers, apps and files

`avow.guard` checks every action an agent takes against its Avow Grant before it happens:
allowed scopes, a `deny` list, hours, `max_amount`, `max_actions_per_minute` / `_per_day`,
and `confirm` (a person must say yes). It has a kill switch, sends events to alert channels
(email, webhooks), and writes a signed, hash-chained receipt for every decision. Typed text
and screenshots never go into receipts; only screenshot hashes do. Action names follow the
draft proposal `spec/proposals/AP-0001-computer-use-actions.md`.

```python
from avow.guard import Action, ActionBlocked, ActionGuard, console_approver, email_alert, only

guard = ActionGuard(grants=[grant], card=card, signer=agent_signer, resolve_key=resolve_key,
                    receipts="receipts.jsonl", approver=console_approver(),
                    on_event=only(("blocked", "bypassed", "stopped"), my_alert))

guard.perform(Action("file.write", "reports", "save summary"), lambda: save())
guard.stop("owner pressed stop")          # refuses everything until guard.resume()
```

With Playwright (`pip install "avowprotocol[playwright]"`), wrap the page the agent uses.
Clicks, typing, submits, uploads and every main-frame navigation (including links, scripts
and server redirects to other hosts) are checked:

```python
from avow.guard.playwright import GuardedPage
page = GuardedPage(guard, browser.new_page(), screenshots=True)
page.goto("https://crm.example.com/")
page.fill("#search", "Ravi")
page.submit("#pay", label="Pay invoice", amount={"value": 1200, "currency": "INR"})
```

A guard constrains only agents that act through it: run the agent where the guard is its
only way to act (its own browser profile, OS user or VM). `examples/guard_demo.py` shows
allow / block / ask in a terminal.

## Avow Monitor: one dashboard for all your guarded agents

A self-hosted dashboard (standard library only, SQLite). Guards send their signed receipts to it;
the monitor checks every signature and that no receipt is missing or changed, shows today's
activity, blocked actions and alerts per agent, emails alerts (one summary per batch, urgent ones
at once), and has a **Stop** button per agent that takes effect at the agent's next check-in
(a few seconds). Nothing leaves your own server.

```sh
export AVOW_MONITOR_ADMIN_TOKEN="$(python -c 'import secrets;print(secrets.token_urlsafe(24))')"
export AVOW_MONITOR_INGEST_TOKEN="$(python -c 'import secrets;print(secrets.token_urlsafe(24))')"
# optional email alerts
export AVOW_MONITOR_SMTP_HOST=smtp.example.com AVOW_MONITOR_SMTP_PORT=587 \
       AVOW_MONITOR_SMTP_USER=alerts@example.com AVOW_MONITOR_SMTP_PASSWORD=... \
       AVOW_MONITOR_SMTP_TO=owner@example.com
avow-monitor --trust trust.json          # operator keys you trust; or --well-known
```

Then connect each guard:

```python
from avow.guard import MonitorLink
MonitorLink(guard, "https://monitor.example.com", token=os.environ["AVOW_MONITOR_INGEST_TOKEN"]).start()
```

The monitor listens on 127.0.0.1:8790 by default: put it behind HTTPS (nginx, Caddy) to reach
it from other machines, and pass `--secure-cookies`. If the monitor is down, agents keep working
under their rules and send their receipts later. `examples/monitor_demo.py` runs a monitor with
two demo agents on your computer.

## Conformance

Avow Core 0.2 conformant: `tests/test_conformance.py` runs every vector in
`conformance/vectors/` (verify, grant-chains, check-action, receipt-chains, hash, tools,
limits) with the expected error codes. `tests/test_interop.py` checks that objects signed
here verify with the TypeScript SDK (and are byte-identical to what it signs) and vice versa.

```sh
python -m pytest -q
```

## Specification

See `spec/avow-core-0.2.md` in this repository and https://avowprotocol.dev.
