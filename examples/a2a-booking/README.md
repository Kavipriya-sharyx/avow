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
| 3 | The message is changed on the way ("book" becomes "cancel all") | refused: `body_mismatch` |
| 4 | The same signed request is sent again | refused: `replay` |
| 5 | The clinic agent asks for a payment, which its grant does not allow | refused: `scope_denied` |
| 6 | A message arrives with no Avow objects | refused: `malformed` |
| 7 | An impostor sends its own "Northwind" card, signed with its own key | refused: `unknown_key` |

Only the genuine request in step 2 creates a booking. The script exits with code 1 if any step behaves differently, so CI runs it as a test.

## Where Avow sits in A2A

- **A2A agent card:** `capabilities.extensions` has an entry with `uri: "https://avowprotocol.dev/ext/a2a/v1"` and `params: {id, card, card_hash}`.
- **Request message:** `extensions` lists the URI, and `metadata["https://avowprotocol.dev/ext/a2a/v1"]` holds `{envelope, intent, grants, card}`. The envelope signs the canonical JSON of `{messageId, parts}`.
- **Reply:** `metadata["https://avowprotocol.dev/ext/a2a/v1"].receipt`.

Full format: [avowprotocol.dev/ext/a2a/v1](https://avowprotocol.dev/ext/a2a/v1/) and proposal [AP-0003](../../spec/proposals/AP-0003-a2a-binding.md).

## Simplified for the demo

- **Keys:** domain keys come from a static list. In production, use `wellKnownResolver()`, which fetches `https://<domain>/.well-known/avow/jwks.json`.
- **Transport:** the hospital serves plain HTTP on localhost. A2A in production uses HTTPS.
- **Replay memory:** in-memory. A real server needs a shared store, such as Redis or a database table.
- **Errors:** refused requests return HTTP 401 or 403 with a JSON-RPC error whose `data.avow` holds the Avow code. A2A does not yet define an error code for this.
