import { page, config } from "../layout.mjs";

const faqs = [
  {
    id: "why",
    q: "Why another standard?",
    a: `<p>It isn't trying to be one more. There are already good standards for each piece: MCP and A2A for how agents talk, AP2 and FIDO's agentic authentication work for payments, IETF drafts for agent identity, STIR/SHAKEN, VVP and GSMA Open Verifiable Calling for caller identity on the phone network, W3C Verifiable Credentials, OAuth and OpenID Connect.</p>
<p>What's missing is the practical layer that ties them together <em>on the channels people actually use</em>. When an AI agent phones you or writes to you on WhatsApp, none of them tells you, in plain language, who the AI is, who it works for, why it is contacting you, what it is allowed to do, and what it did. Avow is that layer. It carries its objects inside A2A and MCP, references payment mandates instead of copying them, and sits above network caller ID instead of replacing it.</p>`,
  },
  {
    id: "free",
    q: "Is it free?",
    a: `<p>Yes. The spec, the SDK, the CLI and this site are Apache-2.0, including the patent grant. You don't need anyone's permission to implement it, and you don't need a registry to verify a signature: keys are published on the operator's own domain.</p>`,
  },
  {
    id: "control",
    q: "Who controls Avow?",
    a: `<p>Nobody alone. Avow was created by SharyX and is developed in the open. Changes go through public <a href="/community/#proposals">Avow Proposals</a> with at least 14 days of comment, and the project aims for maintainers from at least three organisations before 1.0. SharyX offers a hosted registry, but the protocol never requires a specific registry, vendor or cloud.</p>`,
  },
  {
    id: "adopted",
    q: "Who uses it?",
    a: `<p>Avow Core ${config.specVersion} is a draft dated 1 December 2026. Nobody should read this site as saying that any company, government or standards body has adopted or endorsed it. Standards and organisations named on this site are named to explain how Avow relates to them. If you implement Avow, tell us. That's how a draft becomes a standard.</p>`,
  },
  {
    id: "privacy",
    q: "What about privacy?",
    a: `<ul>
<li>Avow objects carry <strong>hashes</strong> of personal data where possible. An intent shared with third parties can carry a salted hash of your phone number instead of the number itself.</li>
<li>Recordings and transcripts are never put inside Avow objects. Receipts only reference them by hash, and the content stays with the operator under its retention rules.</li>
<li>Registries should keep intents only as long as needed for verification (90 days is the recommended maximum). Public verify pages never show your full number.</li>
<li>Operators remain data controllers under local law (GDPR, India's DPDP Act, CCPA and others). Avow helps them show what they did; it doesn't replace their obligations.</li>
<li>This website sets no cookies and loads no third-party scripts. It counts page views anonymously (path, referrer, language; no IPs stored) and skips that when your browser sends Do Not Track or Global Privacy Control. The verify page sends the code or token you enter to the registry and nothing else. See <a href="/privacy/">Privacy</a>.</li>
</ul>`,
  },
  {
    id: "bad-actors",
    q: "Can't a scammer just not use Avow?",
    a: `<p>Yes, and Avow can't stop that. What it changes is the default: once your bank, clinic or delivery company verifies its calls, a call that claims to be from them <em>without</em> a code stands out. The spec says that a counterparty which has seen Avow from an operator should treat later contact without it as unverified. It works best together with network-level caller identity (STIR/SHAKEN, VVP, OVC), which makes number spoofing harder.</p>`,
  },
  {
    id: "blockchain",
    q: "Is there a blockchain or a token?",
    a: `<p>No. Avow uses boring, widely deployed cryptography: JWS (RFC 7515) signed with Ed25519, JWK sets at a well-known URL, SHA-256 hashes. A Merkle transparency log in the style of Certificate Transparency (RFC 6962) is planned for receipt log heads in a later version.</p>`,
  },
  {
    id: "law",
    q: "Does using Avow make me compliant with AI or telemarketing law?",
    a: `<p>No protocol can do that on its own. Avow makes the facts regulators ask about explicit and checkable: that the agent disclosed it is an AI, on whose behalf it acted, the legal basis, the hours and how often it called, and what it actually did. Whether that satisfies a specific law (for example the EU AI Act's transparency duties, the US TCPA, or India's DPDP Act and TRAI rules) is for you and your lawyers. See the <a href="/use-cases/#regulation">regulation overview</a>.</p>`,
  },
  {
    id: "ai-only",
    q: "Is it only for AI?",
    a: `<p>No. The same objects work for plain machines (a CRM, a webhook sender, an IoT device) and for people who hold their own key, such as a passkey or wallet. AI agents are where the need is most urgent, because they can contact people at scale and act with some autonomy.</p>`,
  },
  {
    id: "name",
    q: "Why “Avow”?",
    a: `<p>To avow is to declare something openly and stand behind it. That's what every agent should do: say who it is and why it's here, and own what it did.</p>`,
  },
];

export default function about() {
  const body = `
<header class="page-head">
  <div class="wrap">
    <p class="eyebrow">About &amp; FAQ</p>
    <h1>The practical trust layer for AI on real channels</h1>
    <p class="lead">AI agents are starting to call people, message them, book things and pay. Avow is a small, open protocol so that every one of those interactions answers five questions anyone can check: who, why, with what permission, untampered, and with what record.</p>
  </div>
</header>
<div class="wrap">
  <section class="section faq" aria-labelledby="faq-h">
    <h2 id="faq-h" class="sr-only">Frequently asked questions</h2>
    ${faqs
      .map(
        (f, i) => `<details id="${f.id}"${i < 2 ? " open" : ""}>
      <summary>${f.q}</summary>
      <div>${f.a}</div>
    </details>`
      )
      .join("\n    ")}
  </section>
  <p class="small muted">More questions, including how Avow compares with MCP, A2A, AP2 and STIR/SHAKEN, are answered on the <a href="/faq/">FAQ page</a>.</p>
  <section class="section">
    <div class="grid grid-3">
      <a class="card" href="/how-it-works/"><h3>How it works</h3><p class="muted">The five objects in plain language, with examples.</p></a>
      <a class="card" href="/use-cases/"><h3>Use cases</h3><p class="muted">Real problems in banking, health, government, commerce and more.</p></a>
      <a class="card" href="/community/"><h3>Get involved</h3><p class="muted">Proposals, contributing, security and roadmap.</p></a>
    </div>
  </section>
</div>
<script>
  // Open the FAQ entry the URL points to (e.g. /about/#privacy).
  (function(){var h=location.hash.slice(1);if(!h)return;var d=document.getElementById(h);if(d&&d.tagName==="DETAILS")d.open=true;})();
</script>
`;
  return page({
    path: "/about/",
    title: "About: why Avow exists and who controls it",
    pageType: "AboutPage",
    crumb: "About",
    description:
      "Why Avow exists, how it relates to existing standards, whether it is free (yes, Apache-2.0), who controls it, and how it handles privacy.",
    body,
  });
}
