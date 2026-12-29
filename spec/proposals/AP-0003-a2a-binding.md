# AP-0003: A2A 1.0 binding

- **Status:** Draft (not normative). Revised 28 Dec 2026: denied receipts, streaming, and what a receipt proves (§5–§7), after review comments on a2aproject/A2A#2725. Open for comment for at least 14 days once posted as an Avow Proposal issue (GOVERNANCE.md).
- **Targets:** Avow Core 0.3 (replaces the A2A line in §9.5 of Core 0.2)
- **Compatibility:** changes where Avow objects go in A2A. Readers SHOULD also accept the Core 0.2 location (`metadata.avow`) during 0.3.
- **Checked against:** A2A 1.0.0 (`specification/a2a.proto` in github.com/a2aproject/A2A, and a2a-protocol.org/latest), December 2026.

## Problem

Core 0.2 §9.5 says: "put the Agent Card's hash and URL in the A2A agent card's `extensions` (key `avow`). Send the Envelope, Intent and Grant in message `metadata.avow`."

That does not match A2A 1.0:

1. In A2A, `AgentCard.capabilities.extensions` is a **list** of `AgentExtension` objects (`uri`, `description`, `required`, `params`), each identified by a URI. There is no key `avow`.
2. An A2A `Message` lists the extensions it uses in `extensions` (a list of URIs). Core 0.2 does not say to do this.
3. Core 0.2 does not say which bytes the envelope's `body_hash` covers for an A2A message. A2A messages are JSON and may be re-serialised by servers, so "the exact bytes" is not stable.
4. Core 0.2 does not say where the Receipt goes in the reply.

## Proposal

### 1. Extension URI

```
https://avowprotocol.dev/ext/a2a/v1
```

The page at that URI documents this binding. A breaking change gets a new URI (`…/v2`). A2A says an agent must not fall back to a different version of an extension.

### 2. A2A agent card

An agent with an Avow identity adds one entry to `capabilities.extensions`:

```json
{
  "capabilities": {
    "extensions": [
      {
        "uri": "https://avowprotocol.dev/ext/a2a/v1",
        "description": "Avow: signed identity, permission and receipts for this agent",
        "required": false,
        "params": {
          "id": "avow:hospital.example:agent:frontdesk",
          "card": "https://hospital.example/.well-known/avow/agents/frontdesk.jwt",
          "card_hash": "sha256:…"
        }
      }
    ]
  }
}
```

- `id` (required): the agent's Avow ID.
- `card` (required): where its Avow Card JWS can be fetched.
- `card_hash` (optional): hash of the Card JWS (§3.3). When present, a client MUST refuse a fetched card with a different hash.
- `required` SHOULD be `false`. A2A advises not to mark data-only extensions as required. An agent that refuses unsigned requests says so with its answer, not with this flag.

A client MUST verify the fetched Avow card with the domain keys of the domain in `id` (§3.3), and MUST check that the card's `sub` equals `id`. The A2A card's own `signatures` (JWS over JCS) are separate and still apply. An Avow card MAY list the A2A skills in `tools`, as in Core 0.2 §9.5.

### 3. Request message

The sender lists the extension URI in `extensions` and puts the Avow objects in `metadata` under the extension URI:

```json
{
  "messageId": "msg-1",
  "role": "ROLE_USER",
  "parts": [{ "text": "Book Dr Rao, Tuesday 10:00, for patient ref 4411" }],
  "extensions": ["https://avowprotocol.dev/ext/a2a/v1"],
  "metadata": {
    "https://avowprotocol.dev/ext/a2a/v1": {
      "envelope": "eyJ…", "intent": "eyJ…", "grants": ["eyJ…"], "card": "eyJ…"
    }
  }
}
```

- `envelope`, `intent`, `grants` (leaf first) are required. `card` is optional; without it the receiver fetches the card named in the sender's A2A agent card or Avow ID.
- The key is the extension URI, as in A2A's own extension examples. This avoids clashes with other extensions' metadata.
- The sender SHOULD also send the `A2A-Extensions` HTTP header with the URI, so the receiver can activate the extension.

### 4. Body hash

For an A2A message, the envelope's `body_hash` is the hash (§3.3) of the canonical JSON (RFC 8785 style, as used for tool descriptions in §4.1) of:

```json
{ "messageId": "<messageId>", "parts": [ … ] }
```

`messageId` ties the envelope to one message. `parts` is the content. Other fields (`role`, `contextId`, `taskId`, `metadata`, `extensions`) are left out: servers may fill or rename them, and `metadata` holds the envelope itself.

### 5. Receipt in the reply

The agent that acted puts its Receipt in the reply's `metadata` under the extension URI:

```json
{ "metadata": { "https://avowprotocol.dev/ext/a2a/v1": { "receipt": "eyJ…" } } }
```

- On a reply `Message`, it also lists the URI in `extensions`.
- On a `Task`, which has no `extensions` field in A2A 1.0, only `metadata` is used. When a task finishes later, the Receipt goes on the final Task or on its last status message.
- All receipts an agent writes, done or denied, are links in its own receipt chain (`log`, `seq`, `prev`, Core §8).

**Streaming and long tasks.** The test for each update is: would someone later need to prove that this specific update was sent? If yes, it gets a receipt. If no, it does not.

- An intermediate update (`TaskStatusUpdateEvent`, `TaskArtifactUpdateEvent` or a status message) that **states a result someone can act on** (a hold placed, a step completed, an artifact delivered) is an action done at that point. It MUST carry its own Receipt in its `metadata` under the extension URI, at its own `seq`.
- The final receipt is the next link in the chain. It does not replace the earlier ones.
- A pure progress update with no such claim ("working", a percentage, a heartbeat) SHOULD NOT carry a receipt, so the chain does not fill with liveness noise.

### 6. Errors and denied receipts

A receiver that requires Avow, and gets a message without it or with objects that fail checkAction (§9.1), refuses the message and does not start a task. It answers with an A2A error. Where the transport allows, the error's `data` carries the Avow result under the extension URI:

```json
{ "code": -32600, "message": "Refused by Avow",
  "data": { "https://avowprotocol.dev/ext/a2a/v1": {
    "code": "scope_denied", "reason": "…", "receipt": "eyJ…" } } }
```

A refusal is a record too, not only a response (Core §8 lists `denied` as an outcome). When it can, the receiver signs a Receipt with `outcome: "denied"`, the Avow error code in `detail.code`, and `envelope`, `intent` and `grant` set to the hashes of the objects it checked. It returns that receipt in the error data. This lets either side show later what was sent and why it was refused, instead of relying on an error neither side kept.

- **Sender authenticated, request refused.** The card, intent and envelope signatures verified, but a later check failed (`scope_denied` and other 403 codes, `body_mismatch`, `audience_mismatch`, `replay`, `duplicate_intent`). The receiver SHOULD sign a denied receipt.
- **Sender not authenticated** (`malformed`, `bad_signature`, `unknown_key` and other signature or format failures, or no Avow objects at all). The receiver MAY sign a denied receipt, but SHOULD rate-limit doing so, for example per sending domain or IP. Otherwise anyone could make it sign, and grow its log, without limit. It MAY keep only an unsigned local log entry instead.
- A denied receipt references only objects the receiver actually received. It MUST NOT include message content beyond what the referenced hashes already commit to.

### 7. What a receipt proves

A receipt proves who recorded it, what it references, and that it was not changed after it was signed, as part of an unbroken chain. It does **not** prove that the decision or the result was correct. That is checked separately, by checking the referenced grant, intent and envelope (and any `evidence` hashes) against the rules. This is why denied receipts carry those hashes. Accepting a result stays the receiver's decision.

## Reference code

- TypeScript: `packages/sdk/src/a2a.ts`. Exports `A2A_EXTENSION_URI`, `withA2aExtension`, `findA2aExtension`, `a2aMessageBody`, `attachToA2aMessage`, `attachA2aReceipt`, `readA2aPayload` and `checkA2aMessage`.
- Tests: `packages/sdk/test/a2a.test.ts`. They cover a full send, check and receipt, re-serialisation, a changed message, replay, the wrong receiver, a missing payload, and the Core 0.2 `metadata.avow` location.
- Example: `examples/a2a-booking`. Two agents over A2A JSON-RPC, with done and denied receipts in one chain.

## Open questions

1. Should `card_hash` be required? Pinning stops a swapped card, but every card update would then mean updating the A2A card too.
2. Which A2A error code should a trust refusal use? (§6 uses -32600 until the A2A maintainers advise.)
3. Should Avow propose this binding to the A2A project's extensions list once two independent implementations exist?
