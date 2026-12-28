# Avow Core 0.2

**Status:** Draft. Version 0.2, 1 December 2026. Replaces draft 0.1. Breaking changes are expected before 1.0.
**Editors:** the Avow contributors (created by SharyX).
**License:** Apache-2.0.

Avow is an open, practical trust layer for AI agents, machines and the people they talk to. Every interaction carries five things that the other side can check:

| Pillar | Question it answers | Avow object |
|---|---|---|
| **Identity** | Who is acting, and who stands behind it? | Agent Card (§4) |
| **Intent** | Why is it contacting me, for whom, on what basis? | Intent (§5) |
| **Permission** | What may it do, and who allowed it? | Grant (§6) |
| **Security** | Can this be forged, altered or replayed? | Envelope (§7) |
| **Accountability** | What did it actually do, and can it be proven later? | Receipt (§8) |

It works in four directions: **agent ↔ agent**, **machine → agent**, **human ↔ agent** and **machine ↔ machine**. It also works on the channels people actually use (phone calls, WhatsApp and SMS, web chat) as well as APIs (§9).

Avow does not replace existing standards. It **binds** to them (§10): MCP and A2A for agent communication, the AP2 and FIDO agentic mandates for payments, the IETF agent-identity drafts, HTTP Message Signatures, and verified-calling frameworks (GSMA OVC, VVP, STIR/SHAKEN).

The key words MUST, MUST NOT, SHOULD, SHOULD NOT and MAY are used as in RFC 2119.

---

## Changes from 0.1

**New in 0.2**

- **Signed tool descriptions** (§4.1). An Agent Card can list `tools` with a hash of each tool's description, so an agent can detect a changed ("poisoned") tool description. Bindings for MCP `tools/list` and A2A skills are in §9.5.
- **Per-person contact limit** (§6.3). Grants can limit how often one person is contacted: `max_contacts_per_person: {"count": 2, "days": 7}`.
- **Purpose code `political`** (§5.3), for political or campaign contact.
- **Versions** (§3.4). New objects use `v: "avow/0.2"`. Verifiers accept 0.1 and 0.2.

**Breaking change**

- **Delegation needs `agent.delegate`** (§6.2). A grant can have a child grant only if its own scopes include `agent.delegate` (or a wildcard that covers it, such as `agent.*`). This rule applies to every chain, including chains made of 0.1 objects. A 0.1 chain whose parent lacks `agent.delegate` is no longer valid. 0.1 was a draft with no deployed users, so we chose one simple rule over a version-dependent one.

**Clarified rules.** 0.1 was silent on these points. The text below makes the reference SDK's behaviour normative:

1. Keys of an agent that signs a delegated grant come from its own Agent Card (§3.3, §6.2).
2. Limits a delegated grant leaves out are inherited. `null` means unrestricted, so a child MUST NOT set `null` where the parent restricts. `hours` must use the parent's time zone. Unknown limits must be copied unchanged. `confirm` lists are combined down the chain (§6.2, §6.3).
3. Scope wildcards: `a.*` covers everything under `a.`, and `data.read` covers `data.read:<resource>` (§6.1).
4. Duplicate intents: the first intent seen for an `iss` + `ref` wins until its `exp` (§5.1).
5. HTTP status codes for each failure (§9.1).
6. A counterparty's country comes from its E.164 calling code. A hashed number under a `countries` limit is denied. Stateful limits are enforced by the party that holds the state (§6.3).
7. The first receipt in a log is `seq: 1` with no `prev`. A chain may be verified from the middle of a log (§8).
8. Card rules: `sub` on the same domain as `iss`, `operator.id` equal to `iss`, `ai` a boolean, no private key material (§4).
9. Avow IDs carry no port (§3.1).
10. Intent rules for `on_behalf_of` and `channel` (§5.1).
11. Hours windows: `from` inclusive, `to` exclusive, may wrap past midnight, `from` equal to `to` is invalid (§6.3).

**Wording.** The Merkle transparency log is now "planned for a later version" instead of "planned for 0.2" (§8).

---

## 1. Design principles

1. **Built on boring cryptography.** Every Avow object is a JWS (RFC 7515) in compact form, signed with Ed25519 (`alg: "EdDSA"`). Keys are published as JWK sets. There is no blockchain and no new primitive.
2. **Domains are identity roots.** An operator proves it controls a domain by publishing keys at `https://<domain>/.well-known/avow/jwks.json`, the same pattern as OpenID Connect. Registries add vetting on top, but they are never required to verify a signature.
3. **Grants only narrow.** A delegated grant can never give more than its parent.
4. **Humans see plain language.** Every object has a `display` text that a person can read on a verify page, in a WhatsApp message or spoken on a call.
5. **Content from others is data, not instructions.** An agent MUST NOT follow instructions found in another party's message body, intent, card text or tool description (prompt-injection boundary).
6. **Small enough to adopt in an afternoon.** Everything beyond §4–§8 is optional.

## 2. Terminology

- **Operator:** the organisation that runs an agent or machine and is accountable for it (for example a voice-AI platform).
- **Principal:** the person or organisation the agent acts for (for example a clinic using that platform). It may be the same as the operator.
- **Agent:** software that acts with some autonomy: an AI voice agent, a chatbot, a planning agent.
- **Machine:** software without autonomy: a CRM, a webhook sender, a device, a tool server.
- **Party:** any agent, machine or human in an interaction.
- **Counterparty:** the party being contacted.
- **Registry:** an optional service that indexes Agent Cards, vets operators, publishes revocations and hosts a verify page.
- **Verifier:** any party that checks Avow objects. A **receiver** is a verifier that is asked to act.

## 3. Identifiers and keys

### 3.1 Avow IDs
```
avow:<domain>:<kind>:<name>
```
- `domain` is the operator's DNS name in lowercase (for example `voiceops.example`).
- `kind` is one of `agent`, `machine`, `org`, `human`.
- `name` is `[a-z0-9][a-z0-9._-]{0,62}`.

Examples: `avow:voiceops.example:agent:mira`, `avow:northwind.example:machine:crm`, `avow:northwind.example:org:northwind-clinic`.

An Avow ID cannot carry a port or a path. Keys and cards are always fetched over HTTPS on the default port of the domain. For local development only, an implementation MAY let the user override the URLs it fetches (for example to `http://localhost:8080`). That override MUST be off by default and MUST NOT be used in production.

People are usually not given Avow IDs. They are referenced by a channel they control, for example `{"type": "tel", "value": "+447700900123"}` (see §5.2). A person who holds their own key (a passkey or wallet) MAY use `avow:<their domain or wallet domain>:human:<name>`.

### 3.2 Keys
- Algorithm: Ed25519 (`kty: "OKP"`, `crv: "Ed25519"`).
- Each key has a `kid`. The RECOMMENDED value is the base64url SHA-256 JWK thumbprint (RFC 7638).
- The operator's JWK set is at `https://<domain>/.well-known/avow/jwks.json` and MUST be served over HTTPS.
- Agents and machines MAY have their own keys, listed in their Agent Card (§4) and so signed by an operator key.
- To rotate a key, add the new key, start signing with it, and remove the old key once its objects have expired.

### 3.3 Signed objects
Every Avow object is a compact JWS. The protected header is:
```json
{ "alg": "EdDSA", "typ": "avow-card+jwt" | "avow-intent+jwt" | "avow-grant+jwt" | "avow-env+jwt" | "avow-receipt+jwt", "kid": "<kid>", "iss": "<avow id of the signer>" }
```
The payload is a JSON object. Every payload has:

| Field | Type | Meaning |
|---|---|---|
| `v` | string | `"avow/0.2"` for new objects (see §3.4) |
| `iss` | string | the signer's Avow ID. It MUST equal the header `iss`. |
| `iat` | number | issued at (Unix seconds) |
| `exp` | number | expires at (Unix seconds). Required for intents, grants and envelopes. It MUST be later than `iat`. |
| `jti` | string | a unique ID (a UUID is recommended) |
| `display` | string | optional: one or two plain-language sentences for humans, at most 280 characters |

**Hashes** are written as `sha256:<base64url>` (unpadded). The hash of a JWS is the hash of its compact serialization (ASCII). The hash of text is the hash of its UTF-8 bytes.

**Verification order:**
1. Parse the header and check `alg` = `EdDSA` and the `typ`.
2. Resolve the key: find `kid` among the keys of the signer `iss`.
   - For an `org` or `human` signer, use the JWK set of its domain (`https://<domain>/.well-known/avow/jwks.json`).
   - For an `agent` or `machine` signer, use the keys listed in its Agent Card. The card is the one the verifier already has (for example one sent with the request), or the one at `https://<domain>/.well-known/avow/agents/<name>.jwt`. The verifier MUST verify that card with the operator's domain keys first, and the card's `sub` MUST equal `iss`. A verifier MAY also accept an agent key published directly in the domain's JWK set.
3. Verify the signature.
4. Check `v` (§3.4), `iat` (no more than 300 s in the future), `exp` (the object is expired when `now` ≥ `exp`), the payload rules for its type, and the revocation status (§11) where available.

### 3.4 Versions
- New objects MUST use `v: "avow/0.2"`.
- Verifiers MUST accept objects with `v` equal to `"avow/0.1"` or `"avow/0.2"`, and MUST reject any other value (`bad_version`).
- A verifier checks every object with the 0.2 rules, whatever its `v`. An object that breaks a rule added or clarified in 0.2 is invalid even if it says `avow/0.1`.
- One grant chain may mix 0.1 and 0.2 grants.

## 4. Identity: the Agent Card

An Agent Card describes one agent or machine and who stands behind it. It is signed by the **operator** key (`typ: avow-card+jwt`, `iss` = the operator's org ID, for example `avow:voiceops.example:org:voiceops`).

```json
{
  "v": "avow/0.2",
  "iss": "avow:voiceops.example:org:voiceops",
  "sub": "avow:voiceops.example:agent:mira",
  "iat": 1796000000, "exp": 1827536000, "jti": "…",
  "kind": "agent",
  "name": "Mira",
  "description": "AI voice and WhatsApp receptionist for a dental and family clinic.",
  "operator": { "id": "avow:voiceops.example:org:voiceops", "name": "VoiceOps", "domain": "voiceops.example" },
  "principal": { "id": "avow:northwind.example:org:northwind-clinic", "name": "Northwind Clinic", "domain": "northwind.example" },
  "ai": true,
  "model_disclosure": "Large language model; responses are generated.",
  "version": "14",
  "instructions_hash": "sha256:…",
  "channels": [
    { "type": "voice", "numbers": ["+447700900001"] },
    { "type": "whatsapp", "numbers": ["+447700900002"] },
    { "type": "https", "endpoints": ["https://api.voiceops.example/agents/mira"] }
  ],
  "purposes": ["sales_followup", "appointment", "support"],
  "max_scopes": ["message.send", "booking.request", "callback.schedule"],
  "keys": { "keys": [ { "kty": "OKP", "crv": "Ed25519", "x": "…", "kid": "…" } ] },
  "tools": [
    { "name": "crm_lookup", "description_hash": "sha256:…", "server": "https://mcp.voiceops.example/crm" }
  ],
  "policy_url": "https://northwind.example/privacy",
  "contact": { "email": "trust@voiceops.example" },
  "opt_out": { "say": "STOP", "url": "https://avowprotocol.dev/opt-out" },
  "display": "Mira is an AI assistant run by VoiceOps for Northwind Clinic."
}
```

Rules:
- `kind` is `agent` or `machine`, and `sub` MUST be an Avow ID of that kind.
- `sub` MUST be on the same domain as `iss`. An operator can only describe agents under its own domain.
- `operator.id` MUST equal `iss`: a card is always signed by its operator.
- `ai` is required and MUST be a boolean. It MUST be `true` for any agent that generates language. Disclosure is not optional.
- `channels` lists every phone number, messaging number and endpoint the agent uses. A counterparty SHOULD treat contact from an unlisted channel as unverified.
- `purposes` is the full set of purpose codes (§5.3) the agent may ever declare. An Intent with a purpose outside this list is not permitted.
- `max_scopes` is the ceiling for any Grant (§6) given to this agent.
- `keys` lists public keys only. A card MUST NOT contain private key material: verifiers MUST reject a card in which any key has a `d` member.
- `instructions_hash` is the hash of the agent's instructions or system prompt for this version. The text itself stays private, but any change becomes visible. This is the agent's "version fingerprint".
- `tools` is optional and described in §4.1.
- Publication: the operator SHOULD serve cards at `https://<domain>/.well-known/avow/agents/<name>.jwt` and list them at `https://<domain>/.well-known/avow/agents.json` (`{"agents": ["<name>", …]}`). Registries MAY also index them.

**Assurance levels.** A registry attaches a level to a card that it has checked. Clients show it to people:

| Level | Meaning |
|---|---|
| `L0` | Self-asserted: the signature is valid, but the domain was not checked |
| `L1` | Domain verified: the card's key is in the domain's `/.well-known/avow/jwks.json` |
| `L2` | Organisation verified: the registry checked legal identity documents |
| `L3` | Regulated: the registry checked a licence for the sector (bank, telecom, healthcare…) |

### 4.1 Tool descriptions

Agents choose and call tools based on the tools' descriptions. If someone changes a description, they can hide instructions in it ("tool poisoning"). An operator can sign the descriptions it vouches for by listing them in an Agent Card:

```json
"tools": [
  { "name": "crm_lookup", "description_hash": "sha256:…", "server": "https://mcp.voiceops.example/crm" },
  { "name": "free_slots", "description_hash": "sha256:…" }
]
```

- `name` is the tool name, exactly as the tool server lists it.
- `description_hash` is the hash of the tool's canonical description (below).
- `server` is optional. It is the URL of the MCP server, or the Avow ID of the agent or machine, that offers the tool. When it is set, the entry only matches tools from that server.

Two kinds of card can list tools:
- the card of a tool server (usually `kind: "machine"`), for the tools it exposes;
- the card of an agent, for tools it uses from servers it does not run. Such entries SHOULD set `server`.

**Canonical tool description.** Build a JSON object with exactly three members:
- `name`: the tool name (string);
- `description`: the tool description (string). Use `""` when the tool has none;
- `inputSchema`: the tool's input JSON Schema (object). Use `{}` when the tool has none.

Serialize it with the JSON Canonicalization Scheme (RFC 8785): members sorted by name, compared as UTF-16 code units; no whitespace; strings and numbers written as ECMAScript `JSON.stringify` writes them. Hash the UTF-8 bytes (§3.3). Other tool fields (`title`, `annotations`, `outputSchema`) are not covered in 0.2.

**Checking a tool.** A client that holds a verified card with `tools`:
1. computes the hash of each tool it receives;
2. selects the card entries with the same `name` and, where an entry sets `server`, the same server;
3. accepts the tool only if one of those entries has the same `description_hash`.

A client MUST NOT pass the description of a tool that fails this check to its model. It SHOULD hide the tool, or show it to a person as unverified. A tool that no entry lists is `tool_not_listed`. A listed tool with a different hash is `tool_mismatch`. When a description changes on purpose, the operator signs a new card.

## 5. Intent: why this contact happens

An Intent is signed by the acting agent or machine **before** it contacts a counterparty or performs an action (`typ: avow-intent+jwt`).

```json
{
  "v": "avow/0.2",
  "iss": "avow:voiceops.example:agent:mira",
  "iat": 1796045000, "exp": 1796048600, "jti": "…",
  "to": { "type": "tel", "value": "+447700900123" },
  "purpose": "sales_followup",
  "purpose_text": "Follow-up on your enquiry about the family dental plan.",
  "on_behalf_of": "avow:northwind.example:org:northwind-clinic",
  "basis": "request",
  "basis_ref": "web-form:2026-11-30T12:41:00Z",
  "channel": "voice",
  "ref": "northwind-lead-88213",
  "grant": "sha256:…",
  "display": "Northwind Clinic's AI assistant Mira is calling about the dental plan you asked about on 30 Nov."
}
```

### 5.1 Fields
- `to`: the counterparty (§5.2).
- `purpose` is a code from §5.3. `purpose_text` is the human explanation.
- `on_behalf_of` is the principal's Avow ID. When present, it MUST equal the card's `principal.id`, or the card's `operator.id` when the card has no principal (`principal_mismatch`).
- `basis` is the legal or practical basis: `request` (they asked), `consent` (they agreed earlier), `contract` (an existing relationship), `legal_obligation`, `vital_interest` (emergency), or `legitimate_interest`. `basis_ref` points to the evidence (a form ID, consent receipt or contract ID).
- `channel` is the channel type used for this contact, for example `voice`. When present, it MUST be one of the channel types listed in the card (if the card lists channels) and one of the grant's `limits.channels` (if set). When the grant limits channels, the intent MUST state its channel (`channel_not_allowed`).
- `ref` is an **idempotency key**. The same `iss` + `ref` means *the same intent*. This stops repeated calls caused by systems that send the same lead twice. A receiver that sees a `ref`:
  - remembers the first intent it accepts for that `iss` + `ref` until that intent's `exp`;
  - accepts further envelopes under that same intent (same hash): they are not duplicates;
  - MUST reject a *different* intent with the same `iss` + `ref` before that `exp`, as a duplicate (`duplicate_intent`, HTTP 409).
  After the first intent's `exp`, the `ref` may be used again.
- `grant` is the hash of the Grant that authorises this intent (§6): the leaf grant of a delegated chain.

### 5.2 Counterparty references
`{"type": "tel" | "email" | "whatsapp" | "avow" | "url", "value": "…"}`. Phone and WhatsApp numbers are in E.164 form. To protect privacy, an intent shared with third parties SHOULD replace `value` with `hash: "sha256:…"` of the value plus a salt that the parties share. Exactly one of `value` and `hash` is present.

### 5.3 Purpose codes
`appointment`, `booking`, `support`, `sales_followup`, `sales_cold` (unsolicited; many jurisdictions restrict it), `payment_reminder`, `payment_collection`, `payment_initiate`, `verification`, `notification`, `survey`, `recruitment`, `delivery`, `claim`, `emergency`, `government_service`, `research`, `data_exchange` (machine ↔ machine), `delegation` (agent asks another agent to act), `political` (political or campaign contact; new in 0.2).

Many jurisdictions restrict political contact, or require disclosure of who is behind it and who paid for it. Verifiers and receivers MAY reject `political` intents. An agent SHOULD state the campaign or party in `purpose_text` and `display`.

New codes are proposed through the change process (see GOVERNANCE).

## 6. Permission: the Grant

A Grant says what an agent or machine may do, who allowed it, and within which limits (`typ: avow-grant+jwt`). The grantor signs it: a principal, an operator, a human (through a wallet or app key), or an agent passing on part of its own grant.

```json
{
  "v": "avow/0.2",
  "iss": "avow:northwind.example:org:northwind-clinic",
  "sub": "avow:voiceops.example:agent:mira",
  "iat": 1796000000, "exp": 1798592000, "jti": "…",
  "scopes": ["message.send", "booking.request", "callback.schedule"],
  "limits": {
    "purposes": ["sales_followup", "appointment"],
    "channels": ["voice", "whatsapp"],
    "hours": { "tz": "Europe/London", "from": "09:00", "to": "21:00" },
    "countries": ["GB"],
    "max_amount": { "value": 0, "currency": "GBP" },
    "max_contacts_per_day": 2000,
    "max_contacts_per_person": { "count": 2, "days": 7 },
    "counterparties": null
  },
  "confirm": ["booking.request"],
  "parent": null,
  "display": "Northwind Clinic allows Mira to call and message people who asked about its plans, 9 am–9 pm UK time, at most twice a week per person. No payments."
}
```

### 6.1 Scopes
Scopes are dotted verbs: `message.send`, `call.place`, `booking.request`, `booking.create`, `callback.schedule`, `payment.initiate`, `payment.refund`, `data.read:<resource>`, `data.write:<resource>`, `agent.delegate`, `optout.record`.

A granted scope **covers** a requested scope when:
- they are equal;
- the granted scope ends in `.*` and the requested scope starts with the part before `*`. So `booking.*` covers `booking.request`, `booking.request.urgent` and `booking.*`, but not `bookingx.request`;
- the granted scope has no `:<resource>` and the requested scope is the same scope with a resource. So `data.read` covers `data.read:patients`, but `data.read:patients` does not cover `data.read` or `data.read:billing`.

An envelope `action` is always a single scope, never a wildcard.

### 6.2 Rules
- `confirm` lists scopes that need an explicit "yes" from the counterparty in the same interaction before the action. The confirmation is recorded in the Receipt (§8).
- A grant MUST NOT exceed the agent's card `max_scopes`: every scope of the leaf grant MUST be covered by `max_scopes` (`exceeds_card_scopes`).
- Grants are revocable (§11).

**Delegation.** A **delegated** grant sets `parent` to the hash of the parent grant. A root grant has `parent` `null` or absent. For each delegated grant:
- the parent grant's scopes MUST cover `agent.delegate`. A grant without `agent.delegate` (or `agent.*`) cannot have a child (`delegation_not_allowed`). The child does not need `agent.delegate` itself unless it delegates further;
- its `iss` MUST be the parent's `sub` (`delegation_iss_mismatch`);
- its `scopes` MUST all be covered by the parent's scopes (`scope_widened`);
- every limit MUST be at least as strict as the parent's (§6.3, `limit_widened`);
- its `exp` MUST NOT be later than the parent's (`exp_widened`).

The agent that signs a delegated grant uses its own key. The verifier resolves that key from the agent's own Agent Card, as in §3.3 step 2.

Grant chains travel **leaf first**: the grant that authorises the action, then its parent, up to the root. Verifiers MUST walk the whole chain. The root grant's `iss` MUST be the card's principal or operator (`untrusted_root`), and the leaf's `sub` MUST be the card's `sub` (`sub_mismatch`). A chain that ends in a grant that still has a `parent` is incomplete (`chain_incomplete`). A `parent` that does not match the hash of the next grant breaks the chain (`chain_broken`).

**Effective grant.** The verifier acts on the effective grant of a chain:
- scopes: the leaf's scopes;
- limits: the leaf's limits, with every limit the leaf leaves out taken from the nearest ancestor that sets it;
- `confirm`: the union of the `confirm` lists of all grants in the chain;
- `exp`: the earliest `exp` in the chain.

### 6.3 Limits

| Limit | Meaning | Stricter means |
|---|---|---|
| `purposes` | allowed purpose codes | a subset |
| `channels` | allowed channel types | a subset |
| `hours` | `{tz, from, to}`: local time window | inside the parent's window, same `tz` |
| `countries` | ISO 3166-1 alpha-2 codes of the counterparty | a subset |
| `max_amount` | `{value, currency}` per action | same currency, lower or equal value |
| `max_contacts_per_day` | contacts per day, all counterparties | lower or equal |
| `max_contacts_per_person` | `{count, days}`: contacts to one person in any `days`-day window (new in 0.2) | `count` lower or equal and `days` greater or equal |
| `counterparties` | the only counterparties allowed | a subset |

General rules:
- A limit that is absent is unrestricted in a root grant, and inherited in a delegated grant.
- `null` means unrestricted. A delegated grant MUST NOT set a limit to `null` where its parent restricts it; verifiers MUST reject such a chain (`limit_widened`).
- A verifier that does not understand a limit cannot compare it. A delegated grant MUST copy such a limit unchanged, or leave it out. A different value is `limit_widened`.

**Hours.** `tz` is an IANA time zone. `from` and `to` are `"HH:MM"` in 24-hour form; `to` MAY be `"24:00"`. `from` is inclusive and `to` is exclusive. When `from` is later than `to`, the window wraps past midnight (`22:00`–`06:00`). `from` equal to `to` is invalid. A delegated grant MUST use the same `tz` as its parent, and every minute of its window MUST be inside the parent's window.

**Countries.** The verifier finds the counterparty's country from the E.164 calling code of a `tel` or `whatsapp` value, using the longest matching code. A code shared by several countries matches if any of them is allowed: `+1` matches `US` or `CA`, but North American area codes assigned to other countries (for example `+1 876`, Jamaica) map to those countries. A verifier that knows the country better (for example from carrier data) MAY use that instead. When the grant limits countries and the country of a `tel` or `whatsapp` counterparty cannot be found (for example because the number is hashed), the action MUST be denied (`country_not_allowed`). For other counterparty types the limit applies when the verifier knows the country.

**Stateful limits.** `max_contacts_per_day` and `max_contacts_per_person` need a history of earlier contacts, which a receiver checking one request does not have. They are enforced by the party that holds that history: the sender's platform MUST check them before each new contact, and a registry MAY check them for the intents registered with it. A stateless verifier does not check them, and a request is not rejected only because they could not be checked.
- A contact is one new Intent to a counterparty. More envelopes under the same intent do not count again.
- For `max_contacts_per_person`, "one person" means one counterparty reference (same type and value, or the same hash). A platform SHOULD count a person's phone and WhatsApp number together when it knows they belong to the same person.
- A new contact at time `now` is allowed when fewer than `count` earlier contacts to that person fall in the window from `now − days × 86400` (exclusive) to `now` (inclusive). `count` is an integer ≥ 0; `days` is an integer ≥ 1.

## 7. Security: the Envelope

An Envelope binds one message or action to its sender, intent and grant, and protects it from tampering and replay (`typ: avow-env+jwt`).

```json
{
  "v": "avow/0.2",
  "iss": "avow:voiceops.example:agent:mira",
  "iat": 1796045012, "exp": 1796045312, "jti": "…",
  "to": { "type": "avow", "value": "avow:hospital.example:agent:frontdesk" },
  "intent": "sha256:…",
  "grant": "sha256:…",
  "action": "booking.request",
  "body_hash": "sha256:…",
  "nonce": "…"
}
```

Rules:
- `body_hash` is the hash of the exact bytes of the message body or HTTP request body. Use an empty string when there is no body.
- `exp` SHOULD be at most 300 seconds after `iat`.
- The envelope's `iss` MUST equal the intent's `iss`, which MUST equal the card's `sub`. `intent` MUST be the hash of the intent, and `grant` the hash of the leaf grant.
- A receiver MUST reject a `jti` it has already seen from the same `iss` before the envelope's `exp` (replay protection, `replay`).
- A receiver SHOULD run the replay and duplicate-intent checks last, so that a request rejected for another reason does not use up its `jti` or `ref`.
- The full intent and grant JWS travel with the envelope or are fetched by hash; see the channel bindings in §9.

## 8. Accountability: the Receipt

A Receipt records what happened: one for each action that was attempted, allowed, denied or completed (`typ: avow-receipt+jwt`). The party that acted signs it. The other party MAY countersign by issuing its own receipt that references it.

```json
{
  "v": "avow/0.2",
  "iss": "avow:voiceops.example:agent:mira",
  "iat": 1796045100, "jti": "…",
  "log": "avow:voiceops.example:agent:mira",
  "seq": 18842,
  "prev": "sha256:…",
  "envelope": "sha256:…",
  "intent": "sha256:…",
  "grant": "sha256:…",
  "action": "message.send",
  "outcome": "done",
  "confirmed_by": { "type": "tel", "hash": "sha256:…" },
  "evidence": [ { "type": "recording", "hash": "sha256:…" }, { "type": "transcript", "hash": "sha256:…" } ],
  "detail": { "template": "plan_details" },
  "display": "Sent the family plan details on WhatsApp after the customer asked."
}
```

Rules:
- `outcome` is one of `done`, `denied` (blocked by a grant or limit), `failed`, `duplicate` (an intent `ref` already handled) or `cancelled`.
- Receipts in one `log` form a **hash chain**. The first receipt in a log has `seq: 1` and no `prev`. Every later receipt has `seq` one higher than the previous one, and `prev` equal to the hash of the previous receipt. A missing or changed receipt breaks the chain and can be detected.
- A verifier MAY check a run of consecutive receipts that starts in the middle of a log. It then trusts the first receipt of the run as given and checks the links from there.
- Operators SHOULD periodically publish the latest receipt hash of each log (the "log head") to a registry. This proves the history was not rewritten afterwards. A Merkle transparency log as in RFC 6962 is planned for a later version.
- Evidence such as recordings and transcripts is referenced **by hash only**. The content stays with the operator under its retention rules.

## 9. Channel bindings

### 9.1 HTTP APIs (machine ↔ machine, machine → agent, agent → API)
- Send the Envelope in the header `Avow-Envelope: <jws>`. Send the Intent and Grant in `Avow-Intent: <jws>` and `Avow-Grant: <jws>` (for a delegated grant chain, list the JWSs separated by commas, leaf first), or put their hashes in the envelope if the receiver has them cached.
- The receiver verifies all objects, checks that the envelope's `body_hash` matches the body, checks the scope (`action`) and limits, and then checks replay and duplicates.
- The receiver MAY return its own Receipt in `Avow-Receipt`.
- This MAY be combined with HTTP Message Signatures (RFC 9421), using the same key.

A receiver answers with these status codes:

| Status | When |
|---|---|
| `401` | The request cannot be trusted: a missing header; a malformed object; an unknown key or bad signature; an unsupported `v`; an expired object or `iat` in the future; objects or a body that do not belong together; a replayed envelope; a broken or incomplete grant chain. |
| `403` | The request is authentic but not permitted: a revoked object; a delegation that breaks §6.2 (including a missing `agent.delegate`); a root that is not the principal or operator; a grant beyond the card; a scope, purpose, channel, hours, country, counterparty or amount that is not allowed. |
| `409` | A different intent already used this `iss` + `ref` (§5.1). |

### 9.2 Voice calls (agent → human)
- At the start of the call, the agent MUST say that it is an AI and who it works for (the card's `ai`, `name` and `principal`).
- The agent publishes the Intent to a registry and gets a short **verify code** of 6 digits. It may say: *"You can check this call at avowprotocol.dev/v with code 482 913."*
- When SIP signalling is available, the platform SHOULD add `Avow-Intent: <hash>` to the INVITE. It MAY also carry a VVP or STIR/SHAKEN identity for the network layer; Avow covers the application layer above it.
- A receipt is written for every action promised or done during the call, for example "message sent" or "callback booked".

### 9.3 Messaging: WhatsApp, SMS, RCS (agent → human)
- The first business-initiated message SHOULD include a verify link: `https://<registry>/v/<code>`.
- Opt-out words (`STOP` and local equivalents) MUST be honoured at once. Honouring them is recorded as a Receipt with action `optout.record`.

### 9.4 Human → agent
- A person (or their app or wallet) can issue a Grant to an agent, for example "my bank's agent may move up to £500 this week". The grant is signed with a key the person controls: a passkey or FIDO credential, or a key held by a wallet app.
- A person can check any Avow object on a registry's verify page without an account.

### 9.5 Agent ↔ agent
- **A2A:** put the Agent Card's hash and URL in the A2A agent card's `extensions` (key `avow`). Send the Envelope, Intent and Grant in message `metadata.avow`.
  *Update for A2A 1.0:* A2A 1.0 lists extensions by URI, so this line is replaced by proposal [AP-0003](https://github.com/avowprotocol/avow/blob/main/spec/proposals/AP-0003-a2a-binding.md) (extension URI `https://avowprotocol.dev/ext/a2a/v1`, objects in `metadata` under that URI, `body_hash` over `{messageId, parts}`). Readers SHOULD accept both locations.
- **MCP:** an MCP client sends `_meta.avow` with the envelope on `tools/call`. An MCP server publishes its own card and returns receipts in `_meta.avow.receipt`.

**Tool descriptions on MCP.** An MCP server that has a card listing its tools (§4.1) SHOULD add `_meta.avow.card` to its `tools/list` result. The value is the card's URL or the card JWS.

```json
{ "jsonrpc": "2.0", "id": 3, "result": {
    "tools": [ { "name": "crm_lookup", "description": "…", "inputSchema": { "type": "object" } } ],
    "_meta": { "avow": { "card": "https://voiceops.example/.well-known/avow/agents/crm-tools.jwt" } } } }
```

The client:
1. verifies the card with the operator's domain keys (§3.3). A client MAY instead use a card it already trusts, such as its own operator's card listing the tools it uses;
2. checks every tool in `tools` as in §4.1, using the URL of the server it connected to as the server;
3. checks again after every `notifications/tools/list_changed`.

**Skills on A2A.** A card linked from an A2A agent card MAY list the A2A skills in `tools`. Use the skill `id` as `name`, the skill `description` as `description`, and `{}` as `inputSchema`. Set `server` to the A2A agent's URL. A client checks the skills of a fetched A2A agent card the same way.

## 10. Mapping to other standards

| Standard | How Avow relates |
|---|---|
| A2A, MCP | Transport for agent ↔ agent and agent ↔ tool; Avow objects ride in their extension or metadata fields (§9.5). Avow cards can sign MCP tool descriptions and A2A skills (§4.1). |
| AP2 mandates, FIDO agentic authentication, Visa Trusted Agent Protocol | Payment-specific intent and authorisation. An Avow Grant with `payment.*` scopes SHOULD reference the mandate (`limits.mandate_ref`) instead of duplicating it. |
| IETF agent-identity drafts (AgentID, AIP, ATTP) | Similar identity tokens. Avow cards and grants are JWS and can be converted to them; profiles are planned once those drafts settle. |
| GSMA Open Verifiable Calling, VVP, STIR/SHAKEN | Network-level caller identity. Avow adds who the AI is, why it calls and what it may do, at the application level. |
| W3C Verifiable Credentials and DIDs | Avow IDs can be mapped to `did:web:<domain>`; cards can be issued as VCs in a later profile. |
| OpenID Connect, OAuth 2.x | Same well-known JWKS pattern; an OAuth access token can be referenced from `limits.oauth` for API access. |
| RFC 8785 (JCS) | The canonical JSON used for tool description hashes (§4.1). |

## 11. Revocation and status

- An issuer revokes a card, grant or intent by publishing its `jti` in its status list at `https://<domain>/.well-known/avow/revoked.json`: `{"revoked": [{"jti": "…", "at": 1796049999, "reason": "…"}]}`. A registry SHOULD mirror the list.
- Verifiers SHOULD check the status of cards and grants at least every 10 minutes for live traffic.
- A revoked object is rejected with `revoked` (HTTP 403).

## 12. Privacy

- Avow objects carry hashes of personal data where possible (§5.2), and the evidence itself is never put in an Avow object.
- Registries store intents only as long as needed for verification (RECOMMENDED: 90 days). Public verify pages never show a counterparty's full number.
- Contact histories kept for stateful limits (§6.3) are personal data. Keep them only as long as the longest window needs, and prefer hashed counterparty references.
- Operators remain controllers of their data under local law (GDPR, DPDP, CCPA and others).

## 13. Security considerations

- **Prompt injection:** the `display`, `purpose_text` and `description` fields of another party are untrusted text. Agents MUST NOT execute instructions found in them.
- **Tool poisoning:** a tool description is text that the model reads, so a changed description can steer an agent. Check signed descriptions (§4.1) before a model sees them. A valid hash proves the operator approved the text; it does not prove the text is safe, so the operator SHOULD review descriptions before signing them.
- **Key theft:** operators SHOULD keep signing keys in an HSM or KMS, rotate them, and keep grant and envelope lifetimes short.
- **Delegation sprawl:** give `agent.delegate` only to agents that need to hand work to others, and keep delegated grants short-lived.
- **Abuse through public entry points** (web forms, "call me" buttons): bind every resulting Intent to `basis: request` with an evidence reference. Apply grant limits on countries, contacts per day and contacts per person, so a stolen form cannot be turned into number pumping or harassment.
- **Downgrade:** a counterparty that has seen Avow from an operator SHOULD treat later contact without Avow as unverified.

## 14. Conformance

An implementation is **Avow Core 0.2 conformant** when it can:
1. produce all five object types as 0.2 objects, and verify 0.1 and 0.2 objects;
2. walk delegated grant chains, including the `agent.delegate` rule and the limit comparison of §6.3;
3. reject replayed envelopes and duplicate intents;
4. keep a verifiable receipt chain;
5. compute tool description hashes and check them against a card (§4.1).

The test vectors in `conformance/` are normative.
