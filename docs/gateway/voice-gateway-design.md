# Avow Gateway: voice design (draft 1)

- **Status:** design draft, for review by the Avow team. Nothing here is built yet.
- **Date:** 23 December 2026
- **Scope:** the voice adapter of the Avow Gateway, and the parts of the gateway that every adapter shares. The API/MCP proxy and the messaging/email adapter come later and reuse the same core.
- **Related:** roadmap "One trust layer for every agent" (Phase 1), spec `avow-core-0.2` §5, §6, §8, §9.2, §11, proposal [AP-0002 witnessed receipts](../../spec/proposals/AP-0002-witnessed-receipts.md).

## 1. Why

Today only agents whose own code signs Avow objects are covered ("Native"). Most AI call platforms will not add an SDK soon. The gateway lets a **call platform or operator** add Avow for all its agents in one place, without changing the agents' prompts or models. Agents covered this way are **Wrapped**: honest about the fact that a gateway signed and watched for them.

For every AI call that goes through the gateway:

1. **Before the call:** check the call is allowed (purpose, hours, country, contact limits, opt-outs, Stop), sign an Intent, get a 6-digit verify code.
2. **When the call starts:** the agent says it is an AI, who it works for, and the code. The SIP INVITE carries the intent hash.
3. **During the call:** each action the agent takes (send a WhatsApp, book an appointment, transfer, mark do-not-call) is checked against the Grant and recorded.
4. **After the call:** a final receipt records the outcome, with hashes of the transcript and recording (never the content).

Anyone can then check the call at avowprotocol.dev with the code, and the operator can prove afterwards what its agents did.

## 2. Goals and non-goals

**Goals**
- Works with any call platform through a small HTTP API ("hook mode"). Later also as a SIP element for platforms that cannot be changed ("SIP mode", §10).
- Adds **no delay to the audio**. All gateway calls happen before dialling, or around tool calls, never in the media path.
- Honest labels: the verify page shows **Wrapped by <gateway operator>**, never plain "Verified", for gateway-signed objects.
- Private by default: phone numbers are hashed in receipts; call content never leaves the operator.
- Open source (Apache-2.0), one Docker image, one config file.

**Non-goals (for draft 1)**
- Network caller ID (STIR/SHAKEN, VVP). The gateway works above it and can carry it later.
- Judging what the agent says. The gateway checks *actions*, not words.
- Voice Passkey. That is a separate Avow 1.0 item; the gateway will be able to require it for money actions later.

## 3. Where it sits (hook mode)

```
  Call platform (e.g. SharyX)                       Avow Gateway                         Avow registry
  ───────────────────────────                       ────────────                         ─────────────
  dialer picks a contact ──── POST /v1/calls ─────▶ policy check (grant, limits,
                                                     opt-outs, Stop)
                                                     sign Intent (agent key) ─────────▶ POST /api/v1/intents
                          ◀── allow + code + say  ◀─ receipt "call.start"      ◀─────── code, verify_url
  originate (SIP header
  Avow-Intent: sha256:…)
  agent speaks: "…AI assistant of Green Leaf Clinic. To check this call,
                 visit avowprotocol.dev and enter 482 913."
  agent wants a tool ──────── POST /v1/calls/:id/actions ▶ check scope + limits
                          ◀── allow | deny | approve
  tool runs ───────────────── POST /v1/actions/:id/result ▶ receipt "whatsapp.send" …
  call ends ───────────────── POST /v1/calls/:id/end ────▶ receipt "call.end"
                                                     (every N min) log head ──────────▶ POST /api/v1/log-heads
```

The gateway is a separate service the platform runs next to its call servers (same region, private network). It is the only place that holds the agents' Avow signing keys.

## 4. Identity and keys

Two kinds of keys, with different jobs:

| Key | Held by | Signs | Why |
|---|---|---|---|
| **Agent key** (one per agent) | the gateway, on the operator's behalf | Intents | The registry already accepts intents signed by a registered agent's key (`POST /api/v1/intents`). No registry change is needed to issue codes. |
| **Gateway key** (one per gateway) | the gateway | Receipts (witnessed) | A receipt says "the gateway saw this happen". It must not pretend the agent signed it (AP-0002). |
| **Operator key** (domain key) | the operator, offline | Agent Cards and Grants | Unchanged from 0.2. The gateway never needs it at run time. |

IDs:
- Agent: `avow:<operator domain>:agent:<name>`, for example `avow:connect.sharyx.ai:agent:greenleaf-priya`.
- Gateway: `avow:<gateway operator domain>:machine:<name>`, for example `avow:connect.sharyx.ai:machine:voice-gateway-che1`. Its card has `"gateway": true` (AP-0002).

**Custody is visible.** An agent whose key lives in a gateway has `"custody": {"gateway": "<gateway id>"}` in its card (AP-0002). The verify page reads this and shows **Wrapped by SharyX voice gateway**. An agent that later adopts the SDK and holds its own key drops the field and becomes **Verified**.

**Key storage:** pilot: a key file encrypted at rest (age or libsodium secretbox), key passphrase from the environment, file mode 600. Later: KMS/HSM adapter (§12).

## 5. Policy: the Grant

Each agent has one Grant, signed by the operator (or by the client it acts for), loaded by the gateway at start-up and on change. The gateway enforces exactly the 0.2 limits, plus AP-0001 action names where useful.

Example for the pilot agent (shown as the grant payload):

```json
{
  "v": "avow/0.2",
  "iss": "avow:connect.sharyx.ai:org:sharyx",
  "sub": "avow:connect.sharyx.ai:agent:greenleaf-priya",
  "iat": 1798012800, "exp": 1800604800, "jti": "…",
  "scopes": ["call.place", "message.send:whatsapp", "booking.create", "call.transfer", "optout.record"],
  "limits": {
    "purposes": ["appointment", "booking", "support", "notification"],
    "channels": ["voice", "whatsapp"],
    "countries": ["IN"],
    "hours": { "tz": "Asia/Kolkata", "from": "09:00", "to": "21:00" },
    "max_contacts_per_day": 200,
    "max_contacts_per_person": { "count": 2, "days": 7 }
  }
}
```

The gateway answers every check with one of three results:

| Result | When | What the platform does |
|---|---|---|
| `allow` | everything fits | go ahead |
| `deny` + reason code | outside the grant, opted out, stopped, expired, revoked | do not call / do not run the tool; the agent tells the person it cannot do that |
| `approve` | a rule says a person must approve (for example any money action) | wait for approval (pilot: not used for voice; deny instead) |

Reason codes reuse the 0.2 codes (`purpose_not_allowed`, `channel_not_allowed`, `hours`, `country`, `limit_exceeded`, `revoked`) plus `opted_out` and `stopped`.

## 6. The HTTP API (hook mode)

All requests come from the platform over a private network, authenticated with a per-platform bearer token (constant-time compare, SHA-256 stored; same as registry admin). JSON in, JSON out. Every request has a timeout budget on the platform side (§9).

### 6.1 `POST /v1/calls`: before dialling

```json
{
  "agent": "avow:connect.sharyx.ai:agent:greenleaf-priya",
  "call_ref": "c0a8f1e2-…",               // platform call id; idempotency key (= intent ref)
  "to": "+919876543210",
  "from": "+918031904402",
  "direction": "outbound",
  "purpose": "appointment",
  "purpose_text": "Reminder of your appointment on 27 December at 11:00.",
  "basis": "contract",
  "basis_ref": "appointment:GL-20817",
  "on_behalf_of": "avow:connect.sharyx.ai:org:green-leaf-clinic",
  "language": "en"
}
```

Answer when allowed:

```json
{
  "result": "allow",
  "call": "gw_01J…",                       // gateway call id
  "code": "482913",
  "verify_url": "https://avowprotocol.dev/v/482913",
  "expires_at": 1798020000,
  "intent_hash": "sha256:…",
  "sip_headers": { "Avow-Intent": "sha256:…" },
  "say": {
    "en": "To check this call is genuine, visit avowprotocol dot dev and enter 4 8 2, 9 1 3.",
    "ta": "…", "hi": "…"
  }
}
```

- The **same `call_ref` twice** returns the same answer (no second code, no second count). This is the intent `ref` rule of §5.1.
- **Code lifetime:** the intent's `exp`, default 2 hours after dialling, so the person can check after the call. Configurable per agent (max 7 days, the registry limit).
- **Spoken code:** digits are read in two groups of three. `say` comes in the agent's language; the platform puts it in the opening line (§8.2). Text per language is in the gateway config, not hard-coded.
- When denied: `{"result": "deny", "reason": "opted_out", "display": "This person asked not to be called."}` and a `denied` receipt is written.

### 6.2 `POST /v1/calls/:call/answered` and `/not-answered`

Marks the call outcome before the conversation (answered, busy, no answer, voicemail). Unanswered calls end with a `call.end` receipt `outcome: cancelled`. The code stays valid until `exp`, so a person who sees a missed call can still check it.

### 6.3 `POST /v1/calls/:call/actions`: before a tool runs

```json
{ "action": "message.send:whatsapp", "detail": { "template": "appointment_details" }, "amount": null }
```
Answer: `{"result": "allow", "action": "act_01J…"}` or `deny` with a reason. Stop, revocation and expiry are checked on every call (the same rule as the Python guard: **Stop always wins**).

### 6.4 `POST /v1/actions/:action/result`

`{"outcome": "done" | "failed", "detail": {…}}` → writes the action's receipt.

### 6.5 `POST /v1/calls/:call/end`

```json
{
  "end_reason": "completed",
  "duration_ms": 92000,
  "evidence": [ { "type": "transcript", "hash": "sha256:…" }, { "type": "recording", "hash": "sha256:…" } ]
}
```
The platform computes the hashes; the gateway never receives the content.

### 6.6 Operator endpoints

| Endpoint | Job |
|---|---|
| `POST /v1/agents/:id/stop` and `/resume` | Stop button: every new call and action is denied at once. Shown on the verify page as "stopped by its operator". |
| `POST /v1/optouts` | Record an opt-out from another source (website, SMS STOP). |
| `GET /v1/receipts?log=&from_seq=` | Export receipts for audits and for Avow Monitor. |
| `GET /health` | Liveness, key loaded, registry reachable, last log head. |

## 7. Receipts

Every decision and outcome is a receipt in the **gateway's log** (one hash chain per gateway, `log` = gateway ID), signed by the gateway key, with `subject` = the agent (AP-0002).

| Action | When | Outcome values |
|---|---|---|
| `call.start` | after `/v1/calls` | `done` (code issued) or `denied` |
| `<tool action>` | after each tool result | `done`, `failed`, `denied` |
| `optout.record` | person asked not to be called | `done` |
| `call.transfer` | transfer to a person | `done`, `failed` |
| `call.end` | end of call | `done` (spoke), `cancelled` (no answer), `failed` |

- Counterparties are referenced by `hash` with the operator's salt (§5.2), never by number.
- **Log heads** go to the registry every 10 minutes and at shutdown (`POST /api/v1/log-heads`), so the log cannot be rewritten later. This already works for SHARYX CONNECT.
- Receipts are stored in the gateway database and kept as long as the operator's retention rule (default 1 year). They hold no personal data except hashes.

## 8. SharyX integration (the pilot adapter)

Everything below is **behind a per-agent switch** (`avow.enabled`, off by default). With the switch off, SharyX behaves exactly as today. The code lives in the SharyX repository, not in Avow.

| Step | SharyX file | Change |
|---|---|---|
| 1. Before dialling | `apps/runtime/src/dialer/dialer.ts` | For an Avow agent, call `POST /v1/calls` before `buildOriginate`. On `deny`, close the contact with the reason (no call). On `allow`, add `sip_h_Avow-Intent=<hash>` to the originate variables and keep `code` and `say` with the contact. |
| 2. Opening line | `call-handler.ts` / agent opening line | New placeholder `${avow_code_line}`. If the agent's opening line does not contain it, the runtime adds the `say` text right after the first sentence (AI disclosure stays first). |
| 3. Tools | `toolsFor()` in `call-handler.ts` | Wrap each `SessionTool` so its `execute` calls `/actions` first and `/result` after. A denied tool returns a short message for the model ("not allowed: …"). `mark_do_not_call` maps to `optout.record`. |
| 4. Call end | `session.done` handler | `POST /v1/calls/:call/end` with end reason, duration and transcript/recording hashes. |
| 5. Unanswered | dialer, no-answer path | `POST /v1/calls/:call/not-answered`. |
| 6. Stop | dashboard (later) | A "Stop agent (Avow)" button that calls the gateway. |

**Inbound calls** (draft 2): a person calls the agent and asks "are you real?". A tool `avow_verify_code` creates an intent with `basis: request` and reads out the code. Not needed for the first pilot.

**SIP header honesty:** `Avow-Intent` reaches the far end only on SIP-to-SIP calls. On calls to Indian mobile numbers through Plivo it is dropped at the phone network. The spoken code is what the person actually uses; the header is for SIP partners and future network support.

## 9. Failure behaviour

| Failure | Default | Configurable |
|---|---|---|
| Gateway does not answer `/v1/calls` within 1.5 s | **Do not call; retry the contact later.** | `fail_open: true` per agent: call without a code, the agent does not mention a code, the platform logs it. |
| Registry down (no code) | Gateway answers `allow` with `code: null`; agent says nothing about a code; receipt `call.start` notes `detail.code: "unavailable"`. | `require_code: true` → deny instead. |
| Gateway down during a call | Tools: deny (safe side). The call continues; the agent says it will follow up. | `actions_fail_open` per tool, for harmless tools only. |
| Receipt write fails | Action is not allowed (no action without a record). | none |

Default is **fail closed for calls and actions**, because an unrecorded AI call is exactly what Avow is meant to prevent. The pilot will measure how often this happens.

## 10. SIP mode (later, draft 2)

For platforms that cannot be changed: the gateway runs as a SIP element (FreeSWITCH or Kamailio module) between the platform and the carrier. On each outbound INVITE it calls the same core (`/v1/calls`), adds `Avow-Intent`, and **plays a short announcement** with the code before bridging the audio ("This is an AI call from Green Leaf Clinic. Code 482 913."). It can see call start, answer and end, but **not tool actions**, so receipts are limited to `call.start` / `call.end`. That limit is stated on the verify page.

## 11. Data the gateway keeps

| Table | Holds | Kept |
|---|---|---|
| `agents` | agent ID, card, grant, key reference, stopped flag, settings | while configured |
| `calls` | gateway call id, `call_ref`, agent, intent hash, code, status, times | 90 days (matches the registry) |
| `counters` | per agent per day; per agent per hashed person per window | longest window in the grant |
| `optouts` | hashed number, agent or operator scope, time | until withdrawn |
| `receipts` | log, seq, JWS | operator retention (default 1 year) |

No call content, no full phone numbers after the call is placed (the `to` value is needed only to register the intent, then only its hash is kept).

## 12. Security

- **Keys:** encrypted at rest; never logged; a separate key per agent so one leak does not affect others; rotation by adding the new key to the card first (§3.2).
- **API access:** private network only, bearer token per platform, rate limits per agent.
- **Stolen platform token:** an attacker could ask for codes within the grant's limits only; limits per day and per person cap the damage, and every code is receipted. Stop is one call away.
- **Injection:** `purpose_text` and `display` come from the platform and are shown on the verify page. The gateway enforces lengths (280) and strips control characters; the verify page already renders them as text.
- **Abuse via "call me" forms:** `basis: request` must carry `basis_ref`, as in spec §13.

## 13. Pilot plan

- **Where:** SharyX QA test client (Green Leaf Clinic, agent Priya). **Not Oxxy, not any real client.**
- **Who is called:** only team members' own phones, who agree to it.
- **How long:** 4 weeks after the gateway passes its tests.
- **We measure:** share of calls with a code; gateway time p95 (target under 300 ms); people who looked up the code; wrongly blocked calls (target 0); receipt chain checks (target 100% valid); any reports.
- **Done when:** a short public pilot report is published on avowprotocol.dev.

## 14. Build order

| # | Work | Where | Size |
|---|---|---|---|
| 1 | AP-0002 (witnessed receipts, custody, gateway card) reviewed | `spec/proposals` | 2 days |
| 2 | Verify page + registry show "Wrapped by …" | `apps/registry`, `apps/website` | 2 days |
| 3 | Gateway core: config, keystore, grant checks, counters, opt-outs, receipts, log heads | `apps/gateway` (new) | 1 week |
| 4 | Hook API + tests (unit, plus an end-to-end test against a local registry) | `apps/gateway` | 4 days |
| 5 | Docker image + `gateway.yaml` example + docs page | `apps/gateway`, `apps/website` | 2 days |
| 6 | SharyX adapter behind `avow.enabled` (dialer, opening line, tools, end) | SharyX repo | 4 days |
| 7 | Pilot on dev, then on the QA client | SharyX | 4 weeks |
| 8 | SIP mode design (draft 2), inbound `avow_verify_code` | both | later |

## 15. Open questions

1. ~~Operator domain for the pilot.~~ **Decided (23 Dec 2026): `connect.sharyx.ai`**, which already serves `/.well-known/avow/jwks.json`, so the pilot agent can be level L1.
2. **Who signs the pilot Grant:** SharyX as operator, or the (test) client as principal?
3. **Spoken wording** of the code line in English, Tamil and Hindi: needs review by native speakers.
4. **Fail-closed default:** acceptable for real clients later, or should they choose?
5. **Language for the gateway:** TypeScript (same as the registry and SharyX runtime) is assumed here.
