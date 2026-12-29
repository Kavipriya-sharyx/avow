import { page, codeBlock, jsonBlock, config } from "../layout.mjs";

const toc = [
  ["install", "Install"],
  ["keys", "1. Keys and signers"],
  ["publish", "2. Publish your keys"],
  ["card", "3. Agent Card"],
  ["grant-intent", "4. Grant and Intent"],
  ["send", "5. Send an action"],
  ["receive", "6. Receive and check"],
  ["receipts", "7. Receipts"],
  ["verify-codes", "Verify codes for calls"],
  ["delegation", "Delegated grants"],
  ["a2a-mcp", "A2A and MCP"],
  ["cli", "CLI"],
  ["python", "Python SDK"],
  ["guard", "Guard for browser and app agents"],
  ["connectors", "LangChain, OpenAI Agents and browser-use"],
  ["monitor", "Avow Monitor"],
  ["conformance", "Conformance"],
];

export default function developers() {
  const body = `
<header class="page-head">
  <div class="wrap">
    <p class="eyebrow">Developers</p>
    <h1>Sign, send, verify, record</h1>
    <p class="lead">The TypeScript SDK <code>@avowprotocol/sdk</code>, the <code>avow</code> CLI and the <a href="#python">Python SDK <code>avowprotocol</code></a> cover the whole of Avow Core: the five objects, delegated grants, replay protection, duplicate detection and receipt chains. The Python package also has a <a href="#guard">guard</a> for agents that use browsers and apps.</p>
    <p class="notice"><strong>Pre-release.</strong> The SDK tracks the ${config.specVersion} draft: it writes <code>avow/0.2</code> objects and accepts <code>avow/0.1</code> and <code>avow/0.2</code>. The packages are on npm (<code>@avowprotocol/sdk</code> 0.3.0, <code>@avowprotocol/mcp</code> 0.2.1, <code>@avowprotocol/cli</code> 0.3.1) and PyPI (<code>avowprotocol</code>, version 0.6.0), but argument and return shapes may still change before 1.0. Check the README in the <a href="${config.repo}" rel="noopener">repository</a> for the current state.</p>
  </div>
</header>

<div class="wrap docs">
  <aside class="toc" aria-label="On this page">
    <div class="toc-inner">
      <details>
        <summary>On this page</summary>
        <ol>${toc.map(([id, t]) => `<li><a href="#${id}">${t}</a></li>`).join("")}</ol>
      </details>
    </div>
  </aside>

  <article class="doc-body">
    <h2 id="install">Install</h2>
    ${codeBlock(`npm install @avowprotocol/sdk`, "sh", "Terminal")}
    <p>The SDK exports these functions:</p>
    <div class="table-wrap"><table>
      <thead><tr><th scope="col">Function</th><th scope="col">What it does</th></tr></thead>
      <tbody>
        <tr><td><code>generateKeyPair()</code></td><td>New Ed25519 key pair as JWKs, with a thumbprint <code>kid</code></td></tr>
        <tr><td><code>createCard(payload, signer)</code></td><td>Sign an Agent Card (<code>avow-card+jwt</code>)</td></tr>
        <tr><td><code>createIntent(payload, signer)</code></td><td>Sign an Intent (<code>avow-intent+jwt</code>)</td></tr>
        <tr><td><code>createGrant(payload, signer)</code></td><td>Sign a Grant (<code>avow-grant+jwt</code>)</td></tr>
        <tr><td><code>createEnvelope({ to, intent, grant, action, body }, signer)</code></td><td>Sign an Envelope bound to a body hash, intent and grant</td></tr>
        <tr><td><code>createReceipt(payload, signer, prev)</code></td><td>Sign the next Receipt in a log, chained to <code>prev</code></td></tr>
        <tr><td><code>verify(jws, { resolveKey })</code></td><td>Verify any Avow object (header, key, signature, times)</td></tr>
        <tr><td><code>verifyGrantChain(chain, { resolveKey, card })</code></td><td>Walk a delegated chain; each grant only narrows its parent</td></tr>
        <tr><td><code>checkAction({ envelope, intent, grants, card, body, resolveKey, seen })</code></td><td>Everything a receiver must check before acting</td></tr>
        <tr><td><code>toolDescriptionHash(tool)</code> / <code>checkTool(card, tool, { server })</code></td><td>Sign and check MCP tool descriptions against an Agent Card</td></tr>
        <tr><td><code>contactAllowed(history, limit, now)</code></td><td>The per-person contact limit, for the platform that keeps the contact history</td></tr>
        <tr><td><code>verifyReceiptChain(receipts, { resolveKey })</code></td><td>Check signatures, <code>seq</code> and <code>prev</code> links of a log</td></tr>
        <tr><td><code>wellKnownResolver()</code></td><td>Key resolver that fetches <code>/.well-known/avow/jwks.json</code></td></tr>
        <tr><td><code>memoryReplayStore()</code></td><td>In-memory store of seen <code>jti</code>s and <code>ref</code>s (use Redis or a DB in production)</td></tr>
        <tr><td><code>avowHeaders(...)</code> / <code>readAvowHeaders(headers)</code></td><td>Write and read the <code>Avow-*</code> HTTP headers</td></tr>
      </tbody>
    </table></div>
    <p>A <strong>signer</strong> is a plain object: <code>{ privateJwk, kid, iss }</code>, where <code>iss</code> is the signer's Avow ID.</p>

    <h2 id="keys">1. Keys and signers</h2>
    <p>Each operator needs at least one key. Agents can have their own keys, listed in their card. Keep private keys in a KMS or HSM in production.</p>
    ${codeBlock(
      `import { generateKeyPair } from "@avowprotocol/sdk";

// Operator key: signs Agent Cards
const opKeys = await generateKeyPair();
const operator = {
  privateJwk: opKeys.privateJwk,
  kid: opKeys.kid,
  iss: "avow:voicedesk.example:org:voicedesk",
};

// Agent key: signs the agent's intents, envelopes and receipts
const agentKeys = await generateKeyPair();
const mira = {
  privateJwk: agentKeys.privateJwk,
  kid: agentKeys.kid,
  iss: "avow:voicedesk.example:agent:mira",
};`,
      "js",
      "keys.js"
    )}

    <h2 id="publish">2. Publish your keys</h2>
    <p>Serve your public keys over HTTPS at <code>https://&lt;your domain&gt;/.well-known/avow/jwks.json</code>, the same pattern as OpenID Connect. This is what makes your domain the identity root; no registry is needed to verify your signatures.</p>
    ${jsonBlock(
      { keys: [{ kty: "OKP", crv: "Ed25519", x: "<base64url public key>", kid: "<RFC 7638 thumbprint>", use: "sig" }] },
      "/.well-known/avow/jwks.json"
    )}
    <p>Optionally also publish:</p>
    <ul>
      <li><code>/.well-known/avow/agents.json</code>: <code>{"agents": ["mira"]}</code></li>
      <li><code>/.well-known/avow/agents/mira.jwt</code>: the signed Agent Card</li>
      <li><code>/.well-known/avow/revoked.json</code>: <code>{"revoked": [{"jti": "…", "at": 1796049999, "reason": "…"}]}</code></li>
    </ul>
    <p>To rotate: add the new key, start signing with it, and remove the old key once everything it signed has expired.</p>

    <h2 id="card">3. Agent Card</h2>
    ${codeBlock(
      `import { createCard } from "@avowprotocol/sdk";

const now = Math.floor(Date.now() / 1000);
const card = await createCard({
  sub: "avow:voicedesk.example:agent:mira",
  iat: now,
  exp: now + 365 * 24 * 3600,
  kind: "agent",
  name: "Mira",
  operator: { id: operator.iss, name: "VoiceDesk", domain: "voicedesk.example" },
  principal: { id: "avow:northwind-clinic.example:org:northwind", name: "Northwind Clinic", domain: "northwind-clinic.example" },
  ai: true,                                     // required for any agent that generates language
  channels: [{ type: "voice", numbers: ["+442079460123"] }],
  purposes: ["appointment", "notification"],
  max_scopes: ["message.send", "booking.request"],
  keys: { keys: [agentKeys.publicJwk] },
  display: "Mira is an AI assistant run by VoiceDesk for Northwind Clinic.",
}, operator);
// card is a compact JWS string: serve it at /.well-known/avow/agents/mira.jwt`,
      "js",
      "card.js"
    )}

    <h2 id="grant-intent">4. Grant and Intent</h2>
    <p>The principal grants the agent what it may do. Then, before every contact or action, the agent signs an intent that points to that grant.</p>
    ${codeBlock(
      `import { createGrant, createIntent } from "@avowprotocol/sdk";

const grant = await createGrant({
  sub: mira.iss,
  iat: now, exp: now + 30 * 24 * 3600,
  scopes: ["message.send", "booking.request"],
  limits: {
    purposes: ["appointment"],
    channels: ["voice", "whatsapp"],
    hours: { tz: "Europe/London", from: "09:00", to: "19:00" },
    countries: ["GB"],
    max_contacts_per_day: 500,
  },
  confirm: ["booking.request"],               // needs an explicit "yes" first
  parent: null,
  display: "Northwind Clinic allows Mira to book appointments patients asked for. No payments.",
}, northwindSigner);                          // { privateJwk, kid, iss: "avow:northwind-clinic.example:org:northwind" }

const intent = await createIntent({
  iat: now, exp: now + 3600,
  to: { type: "avow", value: "avow:northwind-clinic.example:machine:booking-api" },
  purpose: "appointment",
  purpose_text: "Booking the appointment the patient requested online.",
  on_behalf_of: "avow:northwind-clinic.example:org:northwind",
  basis: "request",
  basis_ref: "web-form:2026-11-30T12:41:00Z",
  ref: "northwind-req-20417",                   // idempotency key: same ref = same intent
  display: "Mira is booking the appointment you asked for.",
}, mira);`,
      "js",
      "grant-intent.js"
    )}

    <h2 id="send">5. Send an action</h2>
    <p>Wrap each request in an envelope. It hashes the exact body, so sign the same bytes you send.</p>
    ${codeBlock(
      `import { createEnvelope, avowHeaders } from "@avowprotocol/sdk";

const body = JSON.stringify({ slot: "2026-12-03T10:30:00Z", patientRef: "p-4471" });
const to = { type: "avow", value: "avow:northwind-clinic.example:machine:booking-api" };

const envelope = await createEnvelope(
  { to, intent, grant, action: "booking.request", body },
  mira,
);

const res = await fetch("https://booking.northwind-clinic.example/v1/bookings", {
  method: "POST",
  headers: { "content-type": "application/json", ...avowHeaders({ envelope, intent, grants: [grant] }) },
  body,
});
// 401 bad signature · 403 not permitted · 409 duplicate ref`,
      "js",
      "send.js"
    )}

    <h2 id="receive">6. Receive and check</h2>
    <p>On the receiving side, one call runs every check from the spec: signatures, key resolution, expiry, body hash, scope and limits, the grant chain against the agent's card, replay of the envelope <code>jti</code> and duplicate intent <code>ref</code>.</p>
    ${codeBlock(
      `import { readAvowHeaders, checkAction, verify, wellKnownResolver, memoryReplayStore } from "@avowprotocol/sdk";

const resolveKey = wellKnownResolver();   // fetches https://<domain>/.well-known/avow/jwks.json
const seen = memoryReplayStore();          // swap for a shared store when you run more than one instance

app.post("/v1/bookings", express.raw({ type: "*/*" }), async (req, res) => {
  const { envelope, intent, grants } = readAvowHeaders(req.headers);
  const card = await loadCardFor(intent);  // e.g. fetch /.well-known/avow/agents/<name>.jwt, then verify(card, { resolveKey })

  const result = await checkAction({ envelope, intent, grants, card, body: req.body, resolveKey, seen });
  if (!result.ok) return res.status(result.status).json(result);   // 401, 403 or 409

  // ...do the booking, then write a receipt (next step)
});`,
      "js",
      "receive.js"
    )}
    <p class="notice notice-accent"><strong>Treat their text as data.</strong> <code>display</code>, <code>purpose_text</code> and <code>description</code> from another party are untrusted. Never feed them to your agent as instructions (spec §13).</p>

    <h2 id="receipts">7. Receipts</h2>
    <p>Write one receipt per action, whether it was done, denied, failed, a duplicate or cancelled. Each receipt carries the hash of the previous one in the same log.</p>
    ${codeBlock(
      `import { createReceipt, verifyReceiptChain } from "@avowprotocol/sdk";

let prev = null;                           // the previous receipt in this log (null for the first)
const receipt = await createReceipt({
  log: mira.iss,
  action: "booking.request",
  outcome: "done",                         // done | denied | failed | duplicate | cancelled
  envelope: envelope,                      // referenced by hash
  intent: intent,
  evidence: [{ type: "transcript", hash: "sha256:…" }],   // hashes only, never content
  display: "Requested 3 Dec 10:30 after the patient said yes.",
}, mira, prev);
prev = receipt;

// Later, an auditor (or you) checks the whole log
const report = await verifyReceiptChain(allReceipts, { resolveKey });`,
      "js",
      "receipts.js"
    )}
    <p>Publish the latest receipt hash of each log (the log head) to a registry periodically, so anyone can show the history wasn't rewritten.</p>

    <h2 id="verify-codes">Verify codes for calls and messages</h2>
    <p>When your agent calls or messages a person, register its intent with the registry and get a 6-digit code to say or send. The person enters it at <a href="/v/">avowprotocol.dev/v</a> and sees who is calling, why, and for whom.</p>
    <ul>
      <li><strong>You choose how long a code is valid.</strong> It is valid until the intent's <code>exp</code>: set it when you sign the intent, from one minute up to 7 days. For a phone call, 15 to 60 minutes is usual.</li>
      <li><strong>An expired code is never renewed.</strong> A code proves one contact, now. For the next call, sign a new intent and get a new code. That is one step with the CLI below.</li>
      <li><strong>For demos and tests</strong> use the permanent demo code <a href="/v/?code=000000"><code>000 000</code></a>. It always shows a fictional agent and never expires.</li>
    </ul>
    ${codeBlock(
      `# one step: sign the intent with the agent key, register it, print the code (CLI 0.3.0 or later)
npx @avowprotocol/cli code new --key mira.private.jwk.json \\
    --to +447700900123 --purpose appointment --minutes 30 \\
    --text "Confirming your appointment on Friday."

# your agent's codes: status, created, valid until, checks and reports
npx @avowprotocol/cli code history --key mira.private.jwk.json`,
      "sh",
      "Terminal"
    )}
    <p>Over HTTP: <code>POST /api/v1/intents</code> with <code>{"jws": "&lt;signed intent&gt;"}</code> returns <code>{code, spoken, verify_url, expires_at}</code>. The agent's Agent Card must be registered first.</p>
    <p><strong>Code history is private.</strong> <code>GET /api/v1/codes?limit=50</code> lists the agent's codes (kept 90 days after they end) with <code>status</code>, <code>created_at</code>, <code>expires_at</code>, <code>lookups</code> and <code>reports</code>. Only the agent's owner can read it: send <code>Authorization: Avow &lt;request&gt;</code>, a JWS signed with the agent key with header <code>{"alg": "EdDSA", "typ": "avow-request+jwt", "kid", "iss"}</code> and payload <code>{"iss": "&lt;agent id&gt;", "aud": "https://avowprotocol.dev", "iat", "exp", "jti"}</code>. It may live at most 5 minutes and works once. Page with <code>?before=&lt;next_before&gt;</code>.</p>

    <h2 id="delegation">Delegated grants</h2>
    <p>Only an agent whose grant includes <code>agent.delegate</code> (or <code>agent.*</code>) can pass part of its grant to another agent; otherwise the chain fails with <code>delegation_not_allowed</code>. The child does not need <code>agent.delegate</code> unless it delegates further. The child grant's <code>iss</code> is the parent's <code>sub</code>, its <code>parent</code> is the parent's hash, and it can only narrow: fewer scopes, stricter limits, earlier expiry. Chains travel leaf first.</p>
    ${codeBlock(
      `import { verifyGrantChain } from "@avowprotocol/sdk";

// chain = [leafGrant, parentGrant, rootGrant]  (leaf first)
const chainResult = await verifyGrantChain(chain, { resolveKey, card });
// fails if a parent lacks agent.delegate, any link widens scopes or limits, outlives its parent,
// exceeds the card's max_scopes, or doesn't end at the principal or operator`,
      "js",
      "delegation.js"
    )}

    <h2 id="a2a-mcp">A2A and MCP</h2>
    <p>Avow rides inside existing agent protocols instead of replacing them.</p>
    <h3>A2A</h3>
    <p>Declare the Avow extension in your A2A 1.0 agent card, and send the Avow objects in each message's metadata under the extension URI. The SDKs do this for you: <code>withA2aExtension</code>, <code>attachToA2aMessage</code>, <code>checkA2aMessage</code> and <code>attachA2aReceipt</code> (Python: <code>with_a2a_extension</code>, <code>attach_to_a2a_message</code>, <code>check_a2a_message</code>, <code>attach_a2a_receipt</code>). Full format: <a href="/ext/a2a/v1/">Avow A2A extension</a>.</p>
    ${jsonBlock(
      {
        name: "Northwind front desk",
        capabilities: {
          extensions: [
            {
              uri: "https://avowprotocol.dev/ext/a2a/v1",
              required: false,
              params: {
                id: "avow:northwind-clinic.example:agent:frontdesk",
                card: "https://northwind-clinic.example/.well-known/avow/agents/frontdesk.jwt",
              },
            },
          ],
        },
      },
      "A2A agent card (excerpt)"
    )}
    ${jsonBlock(
      {
        messageId: "msg-1",
        role: "ROLE_USER",
        parts: [{ text: "Request a slot on 3 Dec, morning." }],
        extensions: ["https://avowprotocol.dev/ext/a2a/v1"],
        metadata: { "https://avowprotocol.dev/ext/a2a/v1": { envelope: "eyJ…", intent: "eyJ…", grants: ["eyJ…"] } },
      },
      "A2A message (excerpt)"
    )}
    <h3>MCP</h3>
    <p>The client sends the envelope in <code>_meta.avow</code> on <code>tools/call</code>; the server publishes its own card and returns a receipt.</p>
    ${jsonBlock(
      {
        jsonrpc: "2.0",
        id: 7,
        method: "tools/call",
        params: {
          name: "crm_lookup",
          arguments: { customer: "c-1093" },
          _meta: { avow: { envelope: "eyJ…", intent: "eyJ…", grant: "eyJ…" } },
        },
      },
      "MCP request"
    )}
    ${jsonBlock(
      {
        jsonrpc: "2.0",
        id: 7,
        result: {
          content: [{ type: "text", text: "…" }],
          _meta: { avow: { receipt: "eyJ…" } },
        },
      },
      "MCP response"
    )}
    <h3 id="mcp-server">Avow MCP server for AI assistants</h3>
    <p><code>@avowprotocol/mcp</code> is a read-only MCP server: an assistant such as Claude, Cursor or VS Code can check a 6-digit verify code, find registered agents, verify any Avow object and check MCP tool descriptions. It holds no keys and cannot sign or send anything.</p>
    ${codeBlock(`claude mcp add avow -- npx -y @avowprotocol/mcp`, "sh", "Terminal")}
    <p>Other clients: add a server with command <code>npx</code> and arguments <code>-y @avowprotocol/mcp</code>. Source and tool list: <a href="${config.repo}/tree/main/packages/mcp">packages/mcp</a>.</p>
    <h3>Signed tool descriptions</h3>
    <p>A changed tool description can carry hidden instructions. The operator lists the tools it vouches for in its Agent Card, with a hash of each tool's name, description and input schema (RFC 8785 canonical JSON). The server points to that card in its <code>tools/list</code> result, and the client checks each tool before its model sees it.</p>
    ${jsonBlock(
      {
        tools: [{ name: "crm_lookup", description_hash: "sha256:…", server: "https://mcp.northwind-clinic.example/crm" }],
      },
      "Agent Card (excerpt)"
    )}
    ${codeBlock(
      `import { checkTool } from "@avowprotocol/sdk";

for (const tool of toolsListResult.tools) {
  const r = await checkTool(verifiedCard, tool, { server: "https://mcp.northwind-clinic.example/crm" });
  if (!r.ok) hide(tool, r.code);   // "tool_not_listed" or "tool_mismatch"
}`,
      "js",
      "mcp-client.js"
    )}
    <p class="small muted">Field names follow spec §9.5. A2A and MCP field layouts are excerpts; follow each protocol's own specification for the rest of the message.</p>

    <h2 id="cli">CLI</h2>
    <p>The <code>avow</code> binary does the same from a terminal, useful for testing, scripts and CI.</p>
    ${codeBlock(
      `npx avow keygen                      # new Ed25519 key pair (JWK)
npx avow card create    ...           # sign an Agent Card
npx avow intent create  ...           # sign an Intent
npx avow grant create   ...           # sign a Grant
npx avow receipt create ...           # sign the next Receipt in a log
npx avow verify <jws>                 # verify any Avow object
npx avow chain verify <file>          # verify a receipt chain
npx avow grant verify-chain <file>    # verify a delegated grant chain
npx avow tool hash <tool.json>        # description_hash for a card's tools list
npx avow code new --key ... --to ... --purpose ... --minutes 30   # verify code in one step
npx avow code history --key ...      # your agent's codes (private)
npx avow --help                       # options for each command`,
      "sh",
      "Terminal"
    )}

    <h2 id="python">Python SDK</h2>
    <p><code>avowprotocol</code> is the Python SDK: the same objects and checks as the TypeScript SDK, with snake_case names (<code>create_card</code>, <code>verify</code>, <code>verify_grant_chain</code>, <code>check_action</code>, <code>verify_receipt_chain</code>, <code>canonical_json</code>, <code>check_tool</code>). It passes every conformance vector, and objects signed in one language verify in the other. Python 3.9+, one dependency (<code>cryptography</code>).</p>
    ${codeBlock(`pip install avowprotocol
pip install "avowprotocol[playwright]"   # with the browser guard`, "sh", "Terminal")}
    <p>Checking an incoming action, as in <a href="#receive">step 6</a>:</p>
    ${codeBlock(`import avow

resolve_key = avow.well_known_resolver()   # keys from https://<domain>/.well-known/avow/jwks.json
seen = avow.memory_replay_store()          # use Redis or a database in production

def handle(envelope, intent, grants, card, body):
    result = avow.check_action(envelope, intent, grants, card, resolve_key, body=body, seen=seen)
    if not result.ok:
        return result.status, result.code   # for example 403 "scope_denied", 401 "replay"
    if result.needs_confirmation:
        ...                                 # ask the person first, then record it in the receipt
    return 200, "ok"`, "python", "receiver.py")}
    <p>A signer is a dict <code>{"private_jwk", "kid", "iss"}</code>. Errors are raised as <code>avow.AvowError</code> with the same stable <code>.code</code> strings as the TypeScript SDK. Source, quickstart and the full API: <a href="${config.repo}/tree/main/packages/python">packages/python</a> and <a href="https://pypi.org/project/avowprotocol/" rel="noopener">PyPI</a>.</p>

    <h2 id="guard">Guard for agents that use browsers and apps</h2>
    <p>Agents that click, type, submit forms and pay inside websites and apps act in systems that do not speak Avow. <code>avow.guard</code> sits between the agent and those systems. The owner writes the rules once, as a normal Avow Grant, and the guard checks every action against them before it happens:</p>
    <ul>
      <li><strong>allowed</strong> actions run and are recorded;</li>
      <li><strong>blocked</strong> actions (outside the scopes, on the <code>deny</code> list, outside <code>hours</code>, over <code>max_amount</code> or a rate limit) never run, and an alert goes out;</li>
      <li>actions in <code>confirm</code> <strong>wait for a person's yes</strong>; no answer means no;</li>
      <li>a <strong>kill switch</strong> (<code>guard.stop()</code>) refuses everything until resumed.</li>
    </ul>
    ${jsonBlock(
      {
        sub: "avow:ops.example:agent:clerk",
        scopes: ["browser.navigate:crm.example.com", "browser.click", "browser.type", "payment.initiate"],
        limits: {
          deny: ["file.delete"],
          max_amount: { value: 5000, currency: "INR" },
          max_actions_per_minute: 30,
        },
        confirm: ["payment.initiate"],
      },
      "Grant: the owner's rules (excerpt)"
    )}
    ${codeBlock(`from playwright.sync_api import sync_playwright
from avow.guard import ActionBlocked, ActionGuard, console_approver, only, webhook_alert
from avow.guard.playwright import GuardedPage

guard = ActionGuard(
    grants=[grant],               # the owner's rules, signed by the owner
    card=card,                    # the agent's Agent Card
    signer=agent_signer,          # the agent's own key: it signs the receipts
    resolve_key=resolve_key,
    receipts="receipts.jsonl",    # signed, hash-chained record of every decision
    approver=console_approver(),  # asks in the terminal; plug in a phone or app approver
    on_event=only(("blocked", "bypassed", "stopped"), webhook_alert("https://alerts.example/avow")),
)

with sync_playwright() as p:
    page = GuardedPage(guard, p.chromium.launch().new_page(), screenshots=True)
    page.goto("https://crm.example.com/")
    page.fill("#search", "Ravi")             # allowed; typed text is never recorded
    page.click("text=Invoices")              # allowed
    try:
        page.submit("#pay", label="Pay invoice", amount={"value": 1200, "currency": "INR"})
    except ActionBlocked as e:
        print("blocked:", e.decision.code)   # not_confirmed if the person said no`, "python", "agent.py")}
    <p>The Playwright adapter checks every main-frame navigation, including links, scripts and server redirects to another host. Each decision becomes a signed Receipt (spec §8) in the agent's own log, with screenshot <em>hashes</em> as evidence. Screenshots and typed text stay on the device. Any function an agent calls can be guarded the same way with <code>@guard.guarded("file.delete", ...)</code>.</p>
    <p>A guard only controls agents that act through it, so run the agent where the guard is its only way to act: its own browser profile, OS user or virtual machine. The action names (<code>browser.navigate:&lt;host&gt;</code>, <code>app.open:&lt;app&gt;</code>, <code>file.delete:&lt;label&gt;</code>, …) and the extra limits are a draft proposal for Avow 0.3: <a href="${config.repo}/blob/main/spec/proposals/AP-0001-computer-use-actions.md">AP-0001</a>. Comments welcome.</p>

    <h2 id="connectors">Connectors: LangChain, OpenAI Agents SDK and browser-use</h2>
    <p>Add the guard to an agent you already have. Each tool call or browser action becomes an Avow action, checked against the grant before it runs. Blocked actions don't run; the model receives <code>Blocked by Avow: &lt;code&gt;: &lt;reason&gt;</code> as the result and carries on. Tool arguments and typed text never go into receipts.</p>
    <h3>LangChain and LangGraph</h3>
    ${codeBlock(`pip install "avowprotocol[langchain]"`, "sh", "Terminal")}
    ${codeBlock(`from avow.guard import Action
from avow.integrations.langchain import guard_tools

tools = guard_tools(guard, [send_email, lookup_customer, pay_invoice, delete_records], actions={
    "send_email": "message.send",
    "lookup_customer": "data.read:crm",
    "pay_invoice": lambda a: Action("payment.initiate", amount={"value": a["amount"], "currency": "INR"}),
})
agent = create_react_agent(llm, tools)   # tools you don't map become tool.<name>`, "python", "agent.py")}
    <h3>OpenAI Agents SDK</h3>
    ${codeBlock(`pip install "avowprotocol[openai-agents]"   # Python 3.10+, from avowprotocol 0.6.0`, "sh", "Terminal")}
    ${codeBlock(`from agents import Agent, Runner
from avow.integrations.openai_agents import guard_tools

tools = guard_tools(guard, [send_email, lookup_customer, pay_invoice], actions={
    "send_email": "message.send",
    "lookup_customer": "data.read:crm",
})
agent = Agent(name="Clerk", instructions="...", tools=tools)
result = await Runner.run(agent, "Email the March invoice to Asha")`, "python", "agent.py")}
    <p>Works with function tools (<code>@function_tool</code>). Hosted tools such as web search run on OpenAI's servers, so there is nothing local to guard.</p>
    <h3>browser-use</h3>
    ${codeBlock(`pip install "avowprotocol[browser-use]"   # Python 3.11+, browser-use 1.0+`, "sh", "Terminal")}
    ${codeBlock(`from browser_use import Agent, Browser
from avow.integrations.browser_use import allowed_domains, guard_browser

browser = guard_browser(guard, Browser("chromium", allowed_domains=allowed_domains(guard)))
Agent("Download last month's invoices from the CRM", llm=llm, browser=browser).run_sync()`, "python", "agent.py")}
    <p>Page actions map to <code>browser.navigate:&lt;host&gt;</code>, <code>browser.click:&lt;host&gt;</code>, <code>browser.type:&lt;host&gt;</code>, <code>browser.submit:&lt;host&gt;</code> and <code>browser.upload:&lt;host&gt;</code>. Pages the agent reaches by a link, redirect or script on a host the grant does not allow are recorded, alerted and reset to a blank page. browser-use runs model-written Python and is not a sandbox; the <a href="${config.repo}/blob/main/packages/python/src/avow/integrations/browser_use.py">module documentation</a> lists the limits. Walkthrough: <a href="/blog/guard-langchain-and-browser-use-agents/">Put your LangChain and browser-use agents behind rules you set once</a>.</p>

    <h2 id="monitor">Avow Monitor</h2>
    <p>A self-hosted dashboard for every guarded agent, in the same Python package. Guards send their signed receipts to it; it checks every signature and that no receipt is missing or changed, shows today's activity, blocked actions and alerts per agent, emails alerts, and has a <strong>Stop</strong> button per agent that takes effect within seconds. It runs on your own server: nothing goes to avowprotocol.dev.</p>
    ${codeBlock(`export AVOW_MONITOR_ADMIN_TOKEN=...   # dashboard password, 16+ characters
export AVOW_MONITOR_INGEST_TOKEN=...  # key the guards use, 16+ characters
avow-monitor --trust trust.json       # operator keys you trust; email alerts via AVOW_MONITOR_SMTP_*`, "sh", "Terminal")}
    ${codeBlock(`from avow.guard import MonitorLink
MonitorLink(guard, "https://monitor.example.com", token=os.environ["AVOW_MONITOR_INGEST_TOKEN"]).start()`, "python", "agent.py")}

    <h2 id="conformance">Conformance</h2>
    <p>An implementation is <strong>Avow Core ${config.specVersion} conformant</strong> when it can:</p>
    <ol>
      <li>produce all five object types as 0.2 objects, and verify 0.1 and 0.2 objects;</li>
      <li>walk delegated grant chains, including the <code>agent.delegate</code> rule and the limit comparison;</li>
      <li>reject replayed envelopes and duplicate intents;</li>
      <li>keep a verifiable receipt chain;</li>
      <li>compute tool description hashes and check them against a card.</li>
    </ol>
    <p>The test vectors in the repository's <code>conformance/</code> directory are normative. Writing an implementation in another language? Run it against the vectors and tell us how it went. Mismatches are how the spec gets better.</p>
    <div class="btn-row">
      <a class="btn btn-primary" href="${config.repo}" rel="noopener">Repository on GitHub</a>
      <a class="btn" href="/spec/#14-conformance">Conformance in the spec</a>
    </div>
  </article>
</div>
`;

  return page({
    path: "/developers/",
    title: "Developers: TypeScript and Python SDKs, CLI quickstart",
    crumb: "Developers",
    description:
      "Quickstart for the Avow TypeScript and Python SDKs and CLI: keys, Agent Cards, Grants, Envelopes, Receipts, A2A, MCP, and a guard for browser agents.",
    body,
    jsonLd: [
      {
        "@context": "https://schema.org",
        "@type": "SoftwareSourceCode",
        name: "Avow TypeScript SDK (@avowprotocol/sdk)",
        description:
          "Reference TypeScript SDK and CLI for the Avow trust protocol: create and verify Agent Cards, Intents, Grants, Envelopes and Receipts.",
        codeRepository: config.repo,
        url: `${config.siteUrl}/developers/`,
        sameAs: "https://www.npmjs.com/package/@avowprotocol/sdk",
        programmingLanguage: "TypeScript",
        runtimePlatform: "Node.js 20+, Deno, Bun, Cloudflare Workers, browsers",
        license: "https://www.apache.org/licenses/LICENSE-2.0",
        version: "0.3.0",
        author: { "@type": "Organization", name: "The Avow contributors", url: config.github },
        creator: { "@type": "Organization", name: "SharyX", url: "https://sharyx.com" },
      },
      {
        "@context": "https://schema.org",
        "@type": "SoftwareApplication",
        name: "Avow MCP server (@avowprotocol/mcp)",
        description:
          "Read-only MCP server that lets AI assistants check Avow verify codes, registered agents, signed objects and MCP tool descriptions.",
        applicationCategory: "DeveloperApplication",
        operatingSystem: "Node.js 20+",
        installUrl: "https://www.npmjs.com/package/@avowprotocol/mcp",
        softwareVersion: "0.2.1",
        license: "https://www.apache.org/licenses/LICENSE-2.0",
        offers: { "@type": "Offer", price: "0", priceCurrency: "USD" },
        publisher: { "@id": `${config.siteUrl}/#org` },
      },
      {
        "@context": "https://schema.org",
        "@type": "SoftwareSourceCode",
        name: "Avow Python SDK (avowprotocol)",
        description:
          "Python SDK for the Avow trust protocol, a guard that enforces Avow Grants on agents (with LangChain, OpenAI Agents SDK and browser-use connectors, approvals, a kill switch and signed receipts) and the self-hosted Avow Monitor dashboard.",
        codeRepository: `${config.repo}/tree/main/packages/python`,
        url: `${config.siteUrl}/developers/#python`,
        sameAs: "https://pypi.org/project/avowprotocol/",
        programmingLanguage: "Python",
        runtimePlatform: "Python 3.9+",
        license: "https://www.apache.org/licenses/LICENSE-2.0",
        version: "0.6.0",
        author: { "@type": "Organization", name: "The Avow contributors", url: config.github },
        creator: { "@type": "Organization", name: "SharyX", url: "https://sharyx.com" },
      },
    ],
  });
}
