import { page, jsonBlock, codeBlock, pillars } from "../layout.mjs";

// All identities below are fictional (reserved .example domains, Ofcom drama numbers).
const OP = "avow:voicedesk.example:org:voicedesk";
const AG = "avow:voicedesk.example:agent:mira";
const PR = "avow:northwind-clinic.example:org:northwind";

const card = {
  v: "avow/0.2",
  iss: OP,
  sub: AG,
  iat: 1796000000,
  exp: 1827536000,
  jti: "6f1c2d0e-…",
  kind: "agent",
  name: "Mira",
  operator: { id: OP, name: "VoiceDesk", domain: "voicedesk.example" },
  principal: { id: PR, name: "Northwind Clinic", domain: "northwind-clinic.example" },
  ai: true,
  version: "7",
  instructions_hash: "sha256:Qm4…",
  channels: [
    { type: "voice", numbers: ["+442079460123"] },
    { type: "whatsapp", numbers: ["+442079460124"] },
  ],
  purposes: ["appointment", "notification"],
  max_scopes: ["message.send", "booking.request"],
  opt_out: { say: "STOP", url: "https://avowprotocol.dev/opt-out" },
  display: "Mira is an AI assistant run by VoiceDesk for Northwind Clinic.",
};

const intent = {
  v: "avow/0.2",
  iss: AG,
  iat: 1796045000,
  exp: 1796048600,
  jti: "b7e0…",
  to: { type: "tel", value: "+442079460999" },
  purpose: "appointment",
  purpose_text: "Booking the appointment you requested online.",
  on_behalf_of: PR,
  basis: "request",
  basis_ref: "web-form:2026-11-30T12:41:00Z",
  channel: "voice",
  ref: "northwind-req-20417",
  grant: "sha256:k9X…",
  display: "Northwind Clinic's AI assistant Mira is calling about the appointment you requested on 30 Nov.",
};

const grant = {
  v: "avow/0.2",
  iss: PR,
  sub: AG,
  iat: 1796000000,
  exp: 1798592000,
  jti: "1a2b…",
  scopes: ["message.send", "booking.request"],
  limits: {
    purposes: ["appointment", "notification"],
    channels: ["voice", "whatsapp"],
    hours: { tz: "Europe/London", from: "09:00", to: "19:00" },
    countries: ["GB"],
    max_contacts_per_day: 500,
    max_contacts_per_person: { count: 2, days: 7 },
  },
  confirm: ["booking.request"],
  parent: null,
  display: "Northwind Clinic allows Mira to call and message patients who asked for an appointment, 9 am–7 pm UK time. No payments.",
};

const envelope = {
  v: "avow/0.2",
  iss: AG,
  iat: 1796045012,
  exp: 1796045312,
  jti: "c3d4…",
  to: { type: "avow", value: "avow:northwind-clinic.example:machine:booking-api" },
  intent: "sha256:Zp7…",
  grant: "sha256:k9X…",
  action: "booking.request",
  body_hash: "sha256:47DEQpj8HBSa-_TImW-5JCeuQeRkm5NMpJWZG3hSuFU",
  nonce: "q8Vt…",
};

const receipt = {
  v: "avow/0.2",
  iss: AG,
  iat: 1796045100,
  jti: "e5f6…",
  log: AG,
  seq: 18842,
  prev: "sha256:Hh2…",
  envelope: "sha256:Wd1…",
  intent: "sha256:Zp7…",
  action: "booking.request",
  outcome: "done",
  confirmed_by: { type: "tel", hash: "sha256:Ue8…" },
  evidence: [{ type: "transcript", hash: "sha256:Mm3…" }],
  display: "Requested a slot on 3 Dec at 10:30 after the patient said yes.",
};

const sections = [
  {
    id: "identity",
    p: pillars[0],
    plain: `<p>An <strong>Agent Card</strong> is the agent's signed ID. The operator (the company that runs the agent) signs it with a key published on its own domain, so anyone can check it without asking a central authority.</p>
<ul>
<li><code>ai: true</code> is mandatory for any agent that generates language. Disclosure isn't optional.</li>
<li><code>channels</code> lists every number and endpoint the agent uses. Contact from an unlisted number should be treated as unverified.</li>
<li><code>purposes</code> and <code>max_scopes</code> are ceilings: no Intent or Grant can go beyond them.</li>
<li><code>instructions_hash</code> fingerprints the agent's instructions. The prompt stays private, but any change becomes visible.</li>
</ul>
<p>A registry can add an <strong>assurance level</strong>: <span class="tag tag-plain">L0</span> self-asserted, <span class="tag tag-plain">L1</span> domain verified, <span class="tag tag-plain">L2</span> organisation verified, <span class="tag tag-plain">L3</span> regulated (a sector licence was checked).</p>`,
    example: card,
    file: "Agent Card payload · typ avow-card+jwt · signed by the operator",
  },
  {
    id: "intent",
    p: pillars[1],
    plain: `<p>An <strong>Intent</strong> is signed <em>before</em> the agent contacts anyone. It says who is being contacted, why, for whom, and on what basis: <code>request</code> (they asked), <code>consent</code>, <code>contract</code>, <code>legal_obligation</code>, <code>vital_interest</code> or <code>legitimate_interest</code>, with a pointer to the evidence.</p>
<ul>
<li><code>purpose</code> is a code from a short list (<code>appointment</code>, <code>support</code>, <code>sales_cold</code>, <code>payment_reminder</code>, <code>delegation</code>…), so software can filter, and <code>display</code> is the plain-language line a person reads.</li>
<li><code>ref</code> is an idempotency key. The same issuer and <code>ref</code> means the <em>same</em> intent, so a lead pushed twice by two systems produces one call, not two.</li>
<li>When an intent is shared with third parties, the phone number can be replaced by a salted hash.</li>
</ul>`,
    example: intent,
    file: "Intent payload · typ avow-intent+jwt · signed by the agent",
  },
  {
    id: "permission",
    p: pillars[2],
    plain: `<p>A <strong>Grant</strong> says what the agent may do and who allowed it: a principal, an operator, a person (with a passkey or wallet key), or another agent passing on part of its own grant.</p>
<ul>
<li><strong>Scopes</strong> are dotted verbs: <code>message.send</code>, <code>call.place</code>, <code>booking.request</code>, <code>payment.initiate</code>, <code>data.read:&lt;resource&gt;</code>, <code>agent.delegate</code>.</li>
<li><strong>Limits</strong> narrow them: purposes, channels, calling hours in a time zone, countries, maximum amount, contacts per day, contacts per person (for example at most 2 in 7 days), named counterparties.</li>
<li><code>confirm</code> lists actions that need an explicit “yes” from the other side first, and that yes goes into the receipt.</li>
<li><strong>Grants only narrow.</strong> Only a grant that includes <code>agent.delegate</code> can be passed on. A delegated grant points to its parent and can never have more scopes, looser limits or a later expiry. Verifiers walk the whole chain.</li>
</ul>`,
    example: grant,
    file: "Grant payload · typ avow-grant+jwt · signed by the principal",
  },
  {
    id: "security",
    p: pillars[3],
    plain: `<p>An <strong>Envelope</strong> wraps one message or action. It binds the exact bytes of the body (by hash) to the sender, its intent and its grant, and it expires within five minutes.</p>
<ul>
<li>A receiver rejects any envelope ID (<code>jti</code>) it has already seen. Replays fail.</li>
<li>Changing a single byte of the body breaks <code>body_hash</code>.</li>
<li><code>action</code> must be a scope the grant allows, within its limits.</li>
<li>Text inside another party's message, intent or card is <strong>data, not instructions</strong>. Agents must not follow it. That's the prompt-injection boundary.</li>
</ul>`,
    example: envelope,
    file: "Envelope payload · typ avow-env+jwt · one per message or action",
  },
  {
    id: "accountability",
    p: pillars[4],
    plain: `<p>A <strong>Receipt</strong> records what happened: every action attempted, allowed, denied or done. The party that acted signs it; the other side can countersign with its own.</p>
<ul>
<li><code>outcome</code> is <code>done</code>, <code>denied</code>, <code>failed</code>, <code>duplicate</code> or <code>cancelled</code>.</li>
<li>Receipts in a log form a <strong>hash chain</strong>: each one carries the hash of the previous one, so a deleted or edited receipt is detectable.</li>
<li>Operators publish the latest hash (the “log head”) to a registry, proving history wasn't rewritten later.</li>
<li>Recordings and transcripts are referenced <strong>by hash only</strong>. The content stays with the operator under its retention rules.</li>
</ul>`,
    example: receipt,
    file: "Receipt payload · typ avow-receipt+jwt · hash-chained per log",
  },
];

export default function how() {
  const objectSections = sections
    .map(
      (s, i) => `<section class="explain" id="${s.id}" aria-labelledby="${s.id}-h">
  <div>
    <p class="eyebrow">0${i + 1} · ${s.p.key}</p>
    <h2 id="${s.id}-h">${s.p.object}: ${s.p.q.charAt(0).toLowerCase() + s.p.q.slice(1)}</h2>
    ${s.plain}
    <p class="small"><a href="/spec/#${["4-identity-the-agent-card", "5-intent-why-this-contact-happens", "6-permission-the-grant", "7-security-the-envelope", "8-accountability-the-receipt"][i]}">Normative text in the spec →</a></p>
  </div>
  <div>
    ${jsonBlock(s.example, s.file)}
  </div>
</section>`
    )
    .join("\n");

  const body = `
<header class="page-head">
  <div class="wrap">
    <p class="eyebrow">How it works</p>
    <h1>Five signed objects. Plain language first.</h1>
    <p class="lead">Every Avow object is a compact JWS signed with Ed25519, with a <code>display</code> sentence a person can read on a verify page, in a WhatsApp message, or hear on a call. Keys live at <code>https://&lt;domain&gt;/.well-known/avow/jwks.json</code>.</p>
    <p class="notice"><strong>Fictional examples.</strong> “VoiceDesk”, “Northwind Clinic” and “Mira” are made up; they use reserved <code>.example</code> domains and UK drama phone numbers. Shortened values are marked with “…”.</p>
  </div>
</header>

<div class="wrap">
  <nav class="section" aria-label="On this page" style="padding-top:2rem">
    <ul class="standards">
      <li><a href="#identity">Identity</a></li><li><a href="#intent">Intent</a></li><li><a href="#permission">Permission</a></li><li><a href="#security">Security</a></li><li><a href="#accountability">Accountability</a></li><li><a href="#verification">Verification</a></li><li><a href="#bindings">Channel bindings</a></li>
    </ul>
  </nav>

  <section class="explain" aria-labelledby="ids-h">
    <div>
      <p class="eyebrow">Before the objects</p>
      <h2 id="ids-h">Names and keys</h2>
      <p>Everything has an <strong>Avow ID</strong>: <code>avow:&lt;domain&gt;:&lt;kind&gt;:&lt;name&gt;</code>, where kind is <code>agent</code>, <code>machine</code>, <code>org</code> or <code>human</code>. The domain is the identity root: whoever controls <code>voicedesk.example</code> controls its keys.</p>
      <p>People usually don't need an Avow ID. They are referred to by a channel they control (a phone number, an email, a WhatsApp number), ideally as a salted hash. Someone with a passkey or wallet can have one if they want to sign grants themselves.</p>
      <p>The <strong>operator</strong> runs the agent and is accountable for it. The <strong>principal</strong> is who the agent acts for. They can be the same organisation.</p>
    </div>
    <div>
      ${jsonBlock(
        {
          keys: [
            {
              kty: "OKP",
              crv: "Ed25519",
              x: "11qYAYKxCrfVS_7TyWQHOg7hcvPapiMlrwIaaPcHURo",
              kid: "Nh8u0WqUe…",
              use: "sig",
            },
          ],
        },
        "https://voicedesk.example/.well-known/avow/jwks.json"
      )}
      ${codeBlock(
        `{ "alg": "EdDSA", "typ": "avow-intent+jwt", "kid": "Nh8u0WqUe…", "iss": "${AG}" }`,
        "json",
        "Protected header of every Avow JWS"
      )}
    </div>
  </section>

${objectSections}

  <section class="explain" id="verification" aria-labelledby="verification-h">
    <div>
      <p class="eyebrow">Checking</p>
      <h2 id="verification-h">How anything is verified</h2>
      <ol class="steps">
        <li>Parse the header. <code>alg</code> must be <code>EdDSA</code> and <code>typ</code> must match the object.</li>
        <li>Find the key: the <code>kid</code> in the signer's <code>jwks.json</code>, or in the Agent Card for agent-signed objects.</li>
        <li>Verify the signature.</li>
        <li>Check the version, issue time (no more than 300&nbsp;s in the future), expiry and, where available, revocation at <code>/.well-known/avow/revoked.json</code>.</li>
        <li>For actions: check the envelope's body hash, that the action is in scope, the limits, the grant chain, replay (<code>jti</code>) and duplicates (<code>ref</code>).</li>
      </ol>
      <p>A registry is <strong>optional</strong>. It adds vetting (assurance levels), mirrors revocations, issues verify codes and hosts a verify page. It is never needed to check a signature.</p>
    </div>
    <div>
      <div class="table-wrap"><table>
        <thead><tr><th scope="col">Answer</th><th scope="col">When</th></tr></thead>
        <tbody>
          <tr><td><code>401</code></td><td>Bad or missing signature, unknown key, expired object</td></tr>
          <tr><td><code>403</code></td><td>Signature fine, but the action is outside the grant: wrong scope, hours, country, amount, purpose</td></tr>
          <tr><td><code>409</code></td><td>Duplicate intent <code>ref</code> (the same request again)</td></tr>
          <tr><td><code>2xx</code></td><td>Allowed. The receiver MAY return its own receipt in <code>Avow-Receipt</code></td></tr>
        </tbody>
      </table></div>
      <p class="small muted">HTTP status codes from the HTTP binding (spec §9.1).</p>
    </div>
  </section>

  <section class="section" id="bindings" aria-labelledby="bindings-h">
    <div class="section-head">
      <p class="eyebrow">Channel bindings</p>
      <h2 id="bindings-h">The same objects, on every channel</h2>
      <p class="muted">Avow is designed for the channels people actually use, not only APIs.</p>
    </div>
    <div class="grid grid-2">
      <article class="card">
        <h3>HTTP APIs</h3>
        <p class="muted">Machine ↔ machine, machine → agent, agent → API.</p>
        <p>Send the envelope, intent and grant as headers. A delegated grant chain is a comma-separated list, leaf first. Can be combined with HTTP Message Signatures (RFC 9421) using the same key.</p>
        ${codeBlock(
          `POST /v1/bookings HTTP/1.1
Host: booking.northwind-clinic.example
Content-Type: application/json
Avow-Envelope: eyJhbGciOiJFZERTQSIsInR5cCI6ImF2b3ctZW52K2p3dCJ9…
Avow-Intent: eyJhbGciOiJFZERTQSIsInR5cCI6ImF2b3ctaW50ZW50K2p3dCJ9…
Avow-Grant: eyJhbGciOiJFZERTQSIsInR5cCI6ImF2b3ctZ3JhbnQrand0In0…`,
          "http"
        )}
      </article>
      <article class="card">
        <h3>Voice calls</h3>
        <p class="muted">Agent → human.</p>
        <p>At the start of the call the agent <strong>must</strong> say it is an AI and who it works for. It publishes its intent to a registry, gets a 6-digit code, and can say: <em>“You can check this call at avowprotocol.dev/v with code 482&nbsp;913.”</em></p>
        <p>Where SIP signalling is available, the INVITE carries <code>Avow-Intent: &lt;hash&gt;</code>, alongside network caller identity such as STIR/SHAKEN or VVP. Avow covers the application layer above it. Every promised action becomes a receipt.</p>
      </article>
      <article class="card">
        <h3>WhatsApp, SMS, RCS</h3>
        <p class="muted">Agent → human.</p>
        <p>The first business-initiated message should include a verify link, <code>https://&lt;registry&gt;/v/&lt;code&gt;</code>. Opt-out words (<code>STOP</code> and local equivalents) must be honoured at once, and honouring them is itself recorded as a receipt with action <code>optout.record</code>.</p>
      </article>
      <article class="card">
        <h3>A2A and MCP</h3>
        <p class="muted">Agent ↔ agent, agent → tool.</p>
        <p><strong>A2A:</strong> put the Agent Card's hash and URL in the A2A agent card's <code>extensions.avow</code>; send envelope, intent and grant in message <code>metadata.avow</code>.</p>
        <p><strong>MCP:</strong> the client sends <code>_meta.avow</code> with the envelope on <code>tools/call</code>; the server publishes its own card and returns receipts in <code>_meta.avow.receipt</code>.</p>
        <p><a href="/developers/#a2a-mcp">Integration snippets →</a></p>
      </article>
      <article class="card">
        <h3>Human grants</h3>
        <p class="muted">Human → agent.</p>
        <p>A person (or their app or wallet) can sign a grant to an agent: <em>“my bank's agent may move up to ₹10,000 this week.”</em> It is signed with a key the person controls, such as a passkey or FIDO credential, or a key held by a wallet app.</p>
        <p>Anyone can check any Avow object on a registry's verify page, without an account.</p>
      </article>
      <article class="card">
        <h3>Revocation and privacy</h3>
        <p class="muted">All channels.</p>
        <p>Issuers revoke a card, grant or intent by listing its <code>jti</code> at <code>/.well-known/avow/revoked.json</code>; verifiers re-check live traffic at least every 10 minutes.</p>
        <p>Objects carry hashes of personal data where possible; evidence is never put inside an object. Public verify pages never show a full phone number.</p>
      </article>
    </div>
  </section>
</div>
`;

  return page({
    path: "/how-it-works/",
    title: "How Avow works: cards, intents, grants, receipts",
    crumb: "How it works",
    description:
      "The five Avow objects in plain language with JSON examples, and how they travel over HTTP, voice calls, WhatsApp and SMS, A2A and MCP.",
    body,
  });
}
