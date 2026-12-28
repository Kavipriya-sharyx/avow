import { page, breadcrumbNav, codeBlock, config } from "../layout.mjs";

export const A2A_EXTENSION_PATH = "/ext/a2a/v1/";

export default function a2aExtension() {
  const crumbs = [{ name: "A2A extension", path: A2A_EXTENSION_PATH }];
  const proposal = `${config.repo}/blob/main/spec/proposals/AP-0003-a2a-binding.md`;
  const body = `
<header class="page-head">
  <div class="wrap">
    ${breadcrumbNav([{ name: "Home", path: "/" }, ...crumbs])}
    <p class="eyebrow">A2A extension · v1 · draft</p>
    <h1>Avow for A2A</h1>
    <p class="lead">This is the extension URI <code>https://avowprotocol.dev/ext/a2a/v1</code>. A2A carries the messages between agents. Avow adds signed identity, permission and receipts inside A2A's own extension points, so an agent can check who sent a request, what they are allowed to do, and get a signed record of what was done.</p>
  </div>
</header>
<div class="wrap">
  <article class="post">
    <p><strong>Status:</strong> draft, proposal <a href="${proposal}" rel="noopener">AP-0003</a>, for <a href="https://a2a-protocol.org/latest/" rel="noopener">A2A 1.0</a>. It replaces the A2A line in §9.5 of Avow Core 0.2. Readers also accept the older <code>metadata.avow</code> location. Naming A2A here explains how Avow fits with it; it does not mean the A2A project endorses Avow.</p>

    <h2 id="agent-card">1. Declare it in the A2A agent card</h2>
    <p>Add one entry to <code>capabilities.extensions</code>. <code>params.id</code> is the agent's Avow ID, <code>params.card</code> is where its Avow Card can be fetched, and <code>params.card_hash</code> (optional) pins that card. Keep <code>required</code> false: A2A advises not to require data-only extensions.</p>
    ${codeBlock(
      `{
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
}`,
      "json",
      "A2A agent card (part)"
    )}
    <p>A client verifies the fetched Avow Card with the domain keys of the domain in <code>id</code>, and checks that the card's <code>sub</code> equals <code>id</code>. The A2A card's own <code>signatures</code> still apply as well.</p>

    <h2 id="message">2. Send the Avow objects with the message</h2>
    <p>List the URI in the message's <code>extensions</code>, and put the Envelope, Intent and Grants (leaf first) in <code>metadata</code>, keyed by the URI. Adding the sender's Card saves the receiver a fetch. Also send the <code>A2A-Extensions</code> HTTP header with the URI.</p>
    ${codeBlock(
      `{
  "messageId": "msg-1",
  "role": "ROLE_USER",
  "parts": [{ "text": "Book Dr Rao, Tuesday 10:00, for patient ref 4411" }],
  "extensions": ["https://avowprotocol.dev/ext/a2a/v1"],
  "metadata": {
    "https://avowprotocol.dev/ext/a2a/v1": {
      "envelope": "eyJ…", "intent": "eyJ…", "grants": ["eyJ…"], "card": "eyJ…"
    }
  }
}`,
      "json",
      "A2A message"
    )}

    <h2 id="body-hash">3. What the signature covers</h2>
    <p>The envelope's <code>body_hash</code> is the hash of the canonical JSON (RFC 8785 style) of <code>{"messageId", "parts"}</code> only. The message ID ties the envelope to one message, and the parts are the content. Other fields are left out because A2A servers may fill in, rename or reorder them. Change one word in the parts and the check fails with <code>body_mismatch</code>.</p>

    <h2 id="receipt">4. Return a receipt</h2>
    <p>The agent that acted puts its signed Receipt in the reply's <code>metadata</code> under the same URI: <code>{"receipt": "eyJ…"}</code>. A reply Message also lists the URI in <code>extensions</code>. A Task has no <code>extensions</code> field in A2A 1.0, so there it goes in <code>metadata</code> only.</p>

    <h2 id="refusals">5. Refusals are records too</h2>
    <p>A refused request gets an A2A error, and its <code>data</code> holds <code>{"code", "reason", "receipt"}</code> under the extension URI. When the sender's signatures check out but the request is refused (an action outside the grant, a changed message, a replay), the receiver signs a Receipt with <code>outcome: "denied"</code>, pointing at the envelope, intent and grant it checked. That receipt goes into the same chain as its <code>done</code> receipts. When the sender cannot be authenticated at all, the receiver may sign one, rate-limited, or just log it, so that strangers cannot make it sign without limit.</p>
    <p>For streaming: an update that states a result someone can act on (a hold placed, a step completed) gets its own receipt in the chain. A pure progress update gets none.</p>
    <p>A receipt proves who recorded what, and that the record was not changed afterwards. It does not prove the decision was right: that is checked against the grant and the hashes the receipt points to.</p>

    <h2 id="code">6. In code</h2>
    ${codeBlock(
      `import {
  a2aMessageBody, attachToA2aMessage, checkA2aMessage, createEnvelope,
} from "@avowprotocol/sdk";

// Sender: sign the message content, then attach the Avow objects.
const envelope = await createEnvelope(
  { to, intent, grant, action: "booking.request", body: a2aMessageBody(message) },
  agentSigner,
);
const signed = attachToA2aMessage(message, { envelope, intent, grants: [grant], card });

// Receiver: check everything before starting a task.
const result = await checkA2aMessage(signed, { resolveKey, seen, audience: myAvowId });
if (!result.ok) refuse(result.code); // e.g. body_mismatch, scope_denied, replay`,
      "js",
      "TypeScript"
    )}
    ${codeBlock(
      `from avow import a2a_message_body, attach_to_a2a_message, check_a2a_message, create_envelope

envelope = create_envelope(
    {"to": to, "intent": intent, "grant": grant, "action": "booking.request", "body": a2a_message_body(message)},
    agent_signer,
)
signed = attach_to_a2a_message(message, {"envelope": envelope, "intent": intent, "grants": [grant], "card": card})

result = check_a2a_message(signed, resolve_key, seen=seen, audience=my_avow_id)`,
      "python",
      "Python"
    )}
    <p><strong>Working example:</strong> <a href="${config.repo}/tree/main/examples/a2a-booking" rel="noopener">examples/a2a-booking</a> runs a clinic agent and a hospital agent on your computer. It shows a booking with a signed receipt, signed "denied" receipts for a changed message, a replay and an action outside the grant, unsigned refusals for a missing envelope and a fake card, and checks the whole receipt chain.</p>
    <p>On the receiving side, pass the sender's <em>domain</em> keys as <code>resolveKey</code> (for example <code>wellKnownResolver()</code>). Never build it from the card inside the message: the check verifies that card against the domain keys first.</p>
    <p>The helpers ship in <code>@avowprotocol/sdk</code> (from 0.3.0) and <code>avowprotocol</code> on PyPI (from 0.5.0). Tests in both languages check each other's messages. More: <a href="/developers/">developer guide</a>, <a href="/blog/avow-mcp-a2a-ap2/">how Avow, MCP, A2A and AP2 fit together</a>, <a href="/spec/">the spec</a>.</p>

    <h2 id="versions">Versions</h2>
    <p>A change that breaks readers gets a new URI (<code>/ext/a2a/v2</code>). A2A says an agent must not fall back to a different version of an extension, so v1 keeps meaning what this page says. Comments are welcome on <a href="${config.repo}" rel="noopener">GitHub</a>.</p>
  </article>
</div>
`;
  return page({
    path: A2A_EXTENSION_PATH,
    title: "Avow A2A extension (v1)",
    description:
      "The Avow extension for A2A 1.0: declare an Avow identity in the agent card, send signed permission with each message, and return a signed receipt.",
    body,
    breadcrumbs: crumbs,
  });
}
