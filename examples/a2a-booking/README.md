# Two agents over A2A, checked by Avow

A clinic's booking agent asks a hospital's front desk agent for an appointment over [A2A 1.0](https://a2a-protocol.org/latest/). Avow checks who is asking, whether the request was changed, whether it was already used, and whether the agent may do what it asks. The hospital returns a signed receipt.

```
Clinic booking agent  ── A2A SendMessage + Avow envelope ──▶  Hospital front desk agent
                      ◀──────────── reply + Avow receipt ───
```

Everything runs on your computer. The hospital agent is a real HTTP server on a random localhost port, and the clinic agent finds it through its A2A agent card. All names are fictional.

## Run it

From the repository root:

```sh
npm ci && npm run build -w @avowprotocol/sdk
node examples/a2a-booking/demo.mjs
```

On its own, outside this repository: copy `demo.mjs` into a new folder, then run `npm install @avowprotocol/sdk@^0.3.0` and `node demo.mjs`.

## What it shows

| Step | What happens | Result |
|---|---|---|
| 1 | The clinic reads the hospital's A2A agent card, finds the Avow extension, fetches the Avow card and checks it against the pinned hash and the hospital's domain key | identity confirmed |
| 2 | The clinic sends a booking request, signed with Avow | booked, with a signed receipt that points to exactly this request |
| 3 | The message is changed on the way ("book" becomes "cancel all") | refused: `body_mismatch`, with a signed "denied" receipt |
| 4 | The same signed request is sent again | refused: `replay`, with a signed "denied" receipt |
| 5 | The clinic agent asks for a payment, which its grant does not allow | refused: `scope_denied`, with a signed "denied" receipt |
| 6 | A message arrives with no Avow objects | refused: `malformed`, logged but not signed |
| 7 | An impostor sends its own "Northwind" card, signed with its own key | refused: `unknown_key`, logged but not signed |
| 8 | The hospital's receipts are checked end to end | one unbroken chain: done, denied, denied, denied |

Only the genuine request in step 2 creates a booking. The script exits with code 1 if any step behaves differently, so CI runs it as a test.

**Why some refusals get a receipt and others don't** (AP-0003 §6): a refusal is a record too. When the sender's signatures check out but the request is refused, the hospital signs a "denied" receipt that points at exactly what it checked, so later nobody can argue about what was sent or why it was refused. When the sender cannot be authenticated at all, the hospital does not sign: otherwise a stranger could make it sign, and grow its log, without limit.

## Where Avow sits in A2A

- **A2A agent card:** `capabilities.extensions` has an entry with `uri: "https://avowprotocol.dev/ext/a2a/v1"` and `params: {id, card, card_hash}`.
- **Request message:** `extensions` lists the URI, and `metadata["https://avowprotocol.dev/ext/a2a/v1"]` holds `{envelope, intent, grants, card}`. The envelope signs the canonical JSON of `{messageId, parts}`.
- **Reply:** `metadata["https://avowprotocol.dev/ext/a2a/v1"].receipt`.
- **Refusal:** a JSON-RPC error whose `data["https://avowprotocol.dev/ext/a2a/v1"]` holds `{code, reason, receipt}`.

Full format: [avowprotocol.dev/ext/a2a/v1](https://avowprotocol.dev/ext/a2a/v1/) and proposal [AP-0003](../../spec/proposals/AP-0003-a2a-binding.md).

## Simplified for the demo

- **Keys:** domain keys come from a static list. In production, use `wellKnownResolver()`, which fetches `https://<domain>/.well-known/avow/jwks.json`.
- **Transport:** the hospital serves plain HTTP on localhost. A2A in production uses HTTPS.
- **Replay memory:** in-memory. A real server needs a shared store, such as Redis or a database table.
- **Errors:** refused requests return HTTP 401 or 403 with JSON-RPC error code -32600. A2A does not yet define an error code for trust refusals.
- **Rate limits:** the hospital simply never signs for unauthenticated senders. A real server may sign some, rate-limited per domain or IP.
