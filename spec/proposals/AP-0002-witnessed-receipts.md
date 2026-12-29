# AP-0002: Gateways, key custody and witnessed receipts

- **Status:** Draft (not normative). Open for comment for at least 14 days once posted as an Avow Proposal issue (GOVERNANCE.md).
- **Targets:** Avow Core 0.3
- **Compatibility:** additive. Adds optional fields to the Agent Card and the Receipt. Verifiers that ignore them still verify every signature correctly; they only lose the "Wrapped" label.
- **Design:** [docs/gateway/voice-gateway-design.md](../../docs/gateway/voice-gateway-design.md)

## Problem

Many agents will never sign Avow objects themselves. A gateway run by the operator or its platform (call platform, API proxy, messaging provider) can do it for them. Today the spec has no way to say:

1. that an agent's key is held by a gateway, not by the agent's own software;
2. that a receipt was written by a gateway that **saw** the action, about an agent that did not sign it.

Without this, a gateway-signed object looks exactly like a Native one, and people would trust it more than they should.

## Proposal

### 1. Gateway card

A gateway is an Avow `machine`. Its Agent Card (§4) adds:

```json
{ "gateway": { "channels": ["voice"], "mode": "hook" } }
```

- `channels`: the channels it covers (`voice`, `whatsapp`, `sms`, `email`, `http`, `mcp`).
- `mode`: `hook` (the platform reports each step to the gateway, including tool actions) or `sip` / `proxy` (the gateway sits in the traffic and sees only what passes through it).

### 2. Key custody

An agent whose signing key is held by a gateway adds to its card:

```json
{ "custody": { "gateway": "avow:connect.sharyx.ai:machine:voice-gateway-che1" } }
```

- The card is still signed by the operator, so the operator states this itself.
- Verifiers and verify pages MUST show such an agent as **Wrapped by <gateway's operator name>**, not as Verified.
- An agent that later holds its own key removes `custody` in a new card.

### 3. Witnessed receipts

A receipt signed by a gateway about another party adds `subject`:

```json
{
  "v": "avow/0.3",
  "iss": "avow:connect.sharyx.ai:machine:voice-gateway-che1",
  "log": "avow:connect.sharyx.ai:machine:voice-gateway-che1",
  "seq": 912, "prev": "sha256:…",
  "subject": "avow:connect.sharyx.ai:agent:greenleaf-priya",
  "intent": "sha256:…",
  "grant": "sha256:…",
  "action": "message.send:whatsapp",
  "outcome": "done",
  "confirmed_by": { "type": "tel", "hash": "sha256:…" },
  "display": "The gateway saw Priya send the appointment details on WhatsApp."
}
```

Rules:
- `subject` is the Avow ID of the agent or machine the receipt is about. When present, the receipt is **witnessed**: it proves the gateway saw the action, not that the subject signed it.
- `iss` MUST be a card with `gateway` (§1), and `subject`'s card MUST name that gateway in `custody`, or list it in a new card field `gateways` (an agent that holds its own key but also routes through a gateway). Otherwise the receipt is rejected (`not_a_gateway`).
- Hash chains work as in §8; the chain is the gateway's log.
- A witnessed receipt covers only what passed through the gateway. Its `display` SHOULD say "seen by the gateway".

### 4. Labels

| Signer of the Intent | Card | Label |
|---|---|---|
| agent key held by the agent | no `custody` | **Verified** |
| agent key held by a gateway | `custody.gateway` | **Wrapped by <operator of the gateway>** |
| nothing found | — | **Unverified** (roadmap Phase 2) |

## Open questions

1. Should `mode: sip` gateways be allowed to write receipts for actions other than `call.start` / `call.end`? (Proposed: no, they cannot see them.)
2. Should a registry require L1 (domain-verified) for gateway cards? (Proposed: yes.)
3. Field names: `subject` vs `about`. `subject` is proposed because `sub` already means "the agent" in cards and grants.
