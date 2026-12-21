import { page, pillars, directions, config, oneParagraph, orgLd } from "../layout.mjs";

export const standardsStrip = [
  "MCP",
  "A2A",
  "AP2",
  "FIDO agentic authentication",
  "Visa Trusted Agent Protocol",
  "IETF agent-identity drafts",
  "HTTP Message Signatures (RFC 9421)",
  "GSMA Open Verifiable Calling",
  "VVP",
  "STIR/SHAKEN",
  "W3C Verifiable Credentials",
  "DIDs (did:web)",
  "OAuth 2.x",
  "OpenID Connect",
  "JOSE: JWS, JWK, EdDSA",
];

export default function home({ useCaseCount }) {
  const pillarCards = pillars
    .map(
      (p, i) => `<article class="card pillar">
  <span class="card-num">0${i + 1} · ${p.key}</span>
  <h3>${p.object}</h3>
  <p class="q">${p.q}</p>
  <p class="muted">${p.plain}</p>
  <span class="typ">${p.typ}</span>
</article>`
    )
    .join("\n");

  const dirCards = directions
    .map(
      (d) => `<a class="card" href="/use-cases/?direction=${d.key}">
  <h3>${d.label}</h3>
  <p class="muted">${d.text}</p>
</a>`
    )
    .join("\n");

  const body = `
<section class="hero">
  <div class="wrap hero-grid">
    <div>
      <p class="eyebrow">Open trust protocol · Apache-2.0</p>
      <h1>Every AI agent should say who it is, why it's here, what it may do — <em>and leave a receipt.</em></h1>
      <p class="lead">Avow gives AI agents, machines and the people they deal with five things anyone can check: identity, intent, permission, security and accountability. On phone calls, WhatsApp and SMS, web chat and APIs, using standards you already run.</p>
      <div class="btn-row">
        <a class="btn btn-primary" href="/spec/">Read the spec</a>
        <a class="btn" href="/developers/">Start building</a>
        <a class="btn" href="/use-cases/">See ${useCaseCount} use cases</a>
      </div>
      <p class="status-note"><span class="dot" aria-hidden="true"></span>Avow Core ${config.specVersion} is a public draft. Breaking changes are expected before 1.0.</p>
    </div>
    <figure class="callcard" aria-label="Example: what a person sees during a verified AI call (fictional)">
      <div class="callcard-top">
        <span class="avatar" aria-hidden="true">M</span>
        <div><strong>Incoming call</strong><span class="muted small">+44 20 7946 0123 · AI agent</span></div>
        <span class="tag" style="margin-left:auto">Verified</span>
      </div>
      <p class="said">“Hello, I'm Mira, an AI assistant calling for Northwind Clinic about your appointment request. You can check this call at <strong>avowprotocol.dev/v</strong> with code <span class="code-pill">482&nbsp;913</span>.”</p>
      <dl class="kv">
        <dt>Who</dt><dd>Mira · AI agent run by VoiceDesk</dd>
        <dt>For</dt><dd>Northwind Clinic</dd>
        <dt>Why</dt><dd>Appointment you asked for on 30 Nov</dd>
        <dt>May</dt><dd>Request a booking, send a confirmation. No payments.</dd>
        <dt>Level</dt><dd>L2 · organisation verified</dd>
      </dl>
      <figcaption class="small muted" style="margin-top:12px">Fictional example. Organisations, number and code are made up.</figcaption>
    </figure>
  </div>
</section>

<section class="section" style="padding-bottom:0">
  <div class="wrap">
    <div class="definition" id="in-one-paragraph">
      <h2>Avow in one paragraph</h2>
      <p>${oneParagraph}</p>
    </div>
  </div>
</section>

<section class="section">
  <div class="wrap">
    <div class="section-head">
      <p class="eyebrow">Five pillars</p>
      <h2>Five questions every interaction should answer</h2>
      <p class="muted">Each answer is a small signed object (a JWS signed with Ed25519), published from a domain the operator controls. No blockchain, no new cryptography. If you have used OpenID Connect, the pattern is familiar.</p>
    </div>
    <div class="grid grid-5">
${pillarCards}
    </div>
    <p style="margin-top:1.2rem"><a href="/how-it-works/">How each object works, with examples →</a></p>
  </div>
</section>

<section class="section">
  <div class="wrap">
    <div class="section-head">
      <p class="eyebrow">Four directions</p>
      <h2>Agents, machines and people, in every direction</h2>
      <p class="muted">The same five objects work whoever starts the conversation.</p>
    </div>
    <div class="grid grid-4">
${dirCards}
    </div>
  </div>
</section>

<section class="section">
  <div class="wrap">
    <div class="section-head">
      <p class="eyebrow">On a real phone call</p>
      <h2>How a verified AI call works</h2>
      <p class="muted">Most people will meet Avow during a call or a WhatsApp message, not in an API. This is the whole flow.</p>
    </div>
    <ol class="flow">
      <li>
        <h3>The agent has a card</h3>
        <p>The operator signs an Agent Card: the agent's name, that it is an AI, who runs it, who it works for, and every number it calls from.</p>
        <span class="obj">Agent Card · Identity</span>
      </li>
      <li>
        <h3>It declares its intent</h3>
        <p>Before dialling, the agent signs an Intent: who it is calling, why, for whom, and on what basis. A registry returns a 6-digit code.</p>
        <span class="obj">Intent · Grant</span>
      </li>
      <li>
        <h3>It says so on the call</h3>
        <p>“I'm an AI assistant calling for Northwind Clinic. You can check this call at avowprotocol.dev/v with code 482&nbsp;913.”</p>
        <span class="obj">Voice binding (§9.2)</span>
      </li>
      <li>
        <h3>You check it</h3>
        <p>On your phone, open <a href="/v/">avowprotocol.dev/v</a> and type the code. You see who is calling, for whom, why, and what it may do. No account needed.</p>
        <span class="obj">Verify page</span>
      </li>
      <li>
        <h3>It leaves a receipt</h3>
        <p>Every action (a message sent, a callback booked, an opt-out recorded) becomes a signed receipt in a hash chain that can't be quietly edited.</p>
        <span class="obj">Receipt · Accountability</span>
      </li>
    </ol>
  </div>
</section>

<section class="section">
  <div class="wrap">
    <div class="section-head">
      <p class="eyebrow">Binds, doesn't replace</p>
      <h2>Works with the standards you already use</h2>
      <p class="muted">Avow is the application layer between them: it carries Avow objects inside A2A and MCP metadata, references AP2 and FIDO payment mandates, and sits above network caller identity. <a href="/about/#why">Why that matters</a>.</p>
    </div>
    <ul class="standards" aria-label="Related standards and protocols">
      ${standardsStrip.map((s) => `<li>${s}</li>`).join("\n      ")}
    </ul>
    <p class="small muted" style="margin-top:1rem">Names are listed to show how Avow relates to each standard. Listing a standard does not mean its authors endorse or use Avow.</p>
  </div>
</section>

<section class="wrap">
  <div class="cta-band">
    <div>
      <h2>Small enough to adopt in an afternoon.</h2>
      <p>Five object types, one key format, a well-known URL. Read the draft, try the SDK, and tell us where it breaks.</p>
    </div>
    <div class="btn-row">
      <a class="btn btn-primary" href="/developers/">Developer quickstart</a>
      <a class="btn" href="/spec/">Spec ${config.specVersion}</a>
      <a class="btn" href="${config.github}" rel="noopener">GitHub</a>
    </div>
  </div>
</section>
`;

  return page({
    path: "/",
    title: "Avow: verifiable identity and receipts for AI agents",
    description:
      "Avow is an open, Apache-2.0 trust protocol for AI agents: verifiable identity, intent, permission and receipts on phone calls, WhatsApp, SMS, chat and APIs.",
    body,
    jsonLd: [
      {
        "@context": "https://schema.org",
        "@graph": [
          orgLd(),
          {
            "@type": "WebSite",
            "@id": `${config.siteUrl}/#website`,
            name: "Avow",
            url: `${config.siteUrl}/`,
            description: oneParagraph,
            inLanguage: "en",
            publisher: { "@id": `${config.siteUrl}/#org` },
          },
        ],
      },
    ],
  });
}
