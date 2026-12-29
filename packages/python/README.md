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

## Connectors for agent frameworks

### LangChain / LangGraph

```sh
pip install "avowprotocol[langchain]"
```

```python
from avow.guard import Action
from avow.integrations.langchain import guard_tools

tools = guard_tools(guard, [send_email, lookup_customer, pay_invoice, delete_records], actions={
    "send_email": "message.send",
    "lookup_customer": "data.read:crm",
    "pay_invoice": lambda a: Action("payment.initiate", amount={"value": a["amount"], "currency": "INR"}),
})
agent = create_react_agent(llm, tools)   # or llm.bind_tools(tools), AgentExecutor, ...
```

Every tool call is checked against the agent's grant before it runs. Blocked calls don't run;
the model gets `Blocked by Avow: <code>: <reason>` as the tool result and can explain or try
something else. Tools you don't map become `tool.<name>` (allow them one by one, or `tool.*`).
Tool arguments are never written to receipts. Sync and async tools are supported.
Full example: `examples/langchain_agent.py`.

### OpenAI Agents SDK

```sh
pip install "avowprotocol[openai-agents]"    # Python 3.10+
```

```python
from agents import Agent, Runner
from avow.guard import Action
from avow.integrations.openai_agents import guard_tools

tools = guard_tools(guard, [send_email, lookup_customer, pay_invoice], actions={   # @function_tool tools
    "send_email": "message.send",
    "lookup_customer": "data.read:crm",
    "pay_invoice": lambda a: Action("payment.initiate", amount={"value": a["amount"], "currency": "INR"}),
})
agent = Agent(name="Clerk", instructions="...", tools=tools)
result = await Runner.run(agent, "pay invoice INV-7")
```

Same rules as LangChain: checked before the tool runs, `Blocked by Avow: <code>: <reason>` back to
the model, unmapped tools become `tool.<name>`, arguments never in receipts. The wrapped tools
keep their name, schema, strict mode, `is_enabled`, `needs_approval`, guardrails and timeouts.
Only `FunctionTool`s can be guarded: hosted tools (`WebSearchTool`, `FileSearchTool`, ...) run on
OpenAI's servers, so leave them out of `guard_tools`. Pass `on_block="raise"` to stop the run with
`ActionBlocked` instead.

### browser-use agents

With [browser-use](https://github.com/browser-use/browser-use) 1.0+ (`pip install "avowprotocol[browser-use]"`, Python 3.11+),
mark the browser and your custom actions; every page action the agent's code takes is checked:

```python
from browser_use import Agent, Browser, Tools
from avow.integrations.browser_use import allowed_domains, guard_browser, guard_tools

browser = guard_browser(guard, Browser("chromium", allowed_domains=allowed_domains(guard)))
tools = guard_tools(guard, my_tools, actions={"lookup_price": "data.read:prices"})
Agent("Find the top story on Hacker News", llm=llm, browser=browser, tools=tools).run_sync()
```

Navigation, clicks, typing, Enter, uploads and downloads become `browser.navigate:<host>`,
`browser.click:<host>`, `browser.type:<host>`, `browser.submit:<host>`, `browser.upload:<host>` and
`browser.download:<host>`; other browser commands that change something become
`browser.cdp.<domain>.<method>:<host>` (denied unless granted), custom actions `tool.<name>`.
Blocked actions don't run: the model gets `Blocked by Avow: <code>: <reason>` and carries on.
Typed text never goes into receipts. If a link, redirect or script takes the page to a host the
grant does not allow, the guard records it, alerts, and resets the tab to about:blank. Reads
(screenshots, page queries, `js()`) need no grant; pass `scripts=True` to make `js()` an action too.
browser-use runs model-written Python and is not a sandbox: see the module docstring for the limits.
Full example: `examples/browser_use_agent.py`.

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

On Windows (PowerShell):

```powershell
$env:AVOW_MONITOR_ADMIN_TOKEN = python -c "import secrets;print(secrets.token_urlsafe(24))"
$env:AVOW_MONITOR_INGEST_TOKEN = python -c "import secrets;print(secrets.token_urlsafe(24))"
avow-monitor --trust trust.json
```

Then connect each guard:

```python
from avow.guard import MonitorLink
MonitorLink(guard, "https://monitor.example.com", token=os.environ["AVOW_MONITOR_INGEST_TOKEN"]).start()
```

The monitor listens on 127.0.0.1:8790 by default: put it behind HTTPS (nginx, Caddy) to reach
it from other machines, and pass `--secure-cookies`. If the monitor is down, agents keep working
under their rules and send their receipts later. Stop always wins: if an action is waiting for a
person's approval when Stop is pressed, a later "yes" does not let it run. `examples/monitor_demo.py` runs a monitor with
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
