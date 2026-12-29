import { page, breadcrumbNav, codeBlock } from "../layout.mjs";

export const CASE_CONNECT_PATH = "/case-studies/sharyx-connect/";

// Facts on this page are checked against the live system. The log head below is public:
// GET https://avowprotocol.dev/api/v1/log-heads?log=<log id>. Update the numbers only after checking them.
const TV_LOG = "avow:connect.sharyx.ai:machine:415b2877-a7a9-4514-935f-0cf544d33516";

export default function caseSharyxConnect() {
  const crumbs = [
    { name: "Use cases", path: "/use-cases/" },
    { name: "SharyX Connect", path: CASE_CONNECT_PATH },
  ];
  const body = `
<header class="page-head">
  <div class="wrap">
    ${breadcrumbNav([{ name: "Home", path: "/" }, ...crumbs])}
    <p class="eyebrow">Case study · in production since December 2026</p>
    <h1>A voice AI that switches real hardware, with a signed receipt for every command</h1>
    <p class="lead">SharyX Connect lets a phone-call AI agent control physical devices: lights, relays, buzzers, a TV, and boards talking over a CAN bus. Every command it receives, done or refused, gets an Avow receipt. Anyone can check those receipts later, and nobody, not even SharyX, can quietly remove one.</p>
  </div>
</header>
<div class="wrap">
  <article class="post">
    <p class="notice"><strong>Disclosure:</strong> SharyX Connect is built by the same team that started Avow. We show it because it is the first production system that uses Avow receipts, and you can check what this page says yourself (see <a href="#check">Check it yourself</a>).</p>

    <h2 id="problem">The problem</h2>
    <p>When an AI agent can only talk, a mistake is a wrong sentence. When it can press buttons in the real world, a mistake is a light left on, a relay switched, a TV changed in the middle of a meeting, or worse. After something goes wrong, people ask three questions:</p>
    <ul>
      <li>Who asked for this, and which AI agent passed it on?</li>
      <li>Was it allowed, refused, or did the device fail?</li>
      <li>Can we trust the log, or could someone have edited it afterwards?</li>
    </ul>
    <p>A normal database log answers the first two. It cannot answer the third: whoever runs the database can change it.</p>

    <h2 id="how">How it works</h2>
    <ol>
      <li><strong>A person speaks.</strong> For example, in Tamil: “F11 LED ஆன் பண்ணுங்க” (“turn on the F11 LED”). The SharyX voice agent understands it and calls the SharyX Connect API.</li>
      <li><strong>Trust checks.</strong> Before anything moves, SharyX Connect runs 10 checks: who the agent is, whether the device belongs to the same organisation, whether the action is on the device's allow-list, whether a policy allows it, whether the command has expired, whether it is a replay, and more.</li>
      <li><strong>Signed command.</strong> An allowed command goes to the device signed with Ed25519. The board checks that signature itself before it switches anything.</li>
      <li><strong>Avow receipt.</strong> When the command ends (done, refused, failed, a repeat, or cancelled), SharyX Connect signs an Avow receipt and adds it to that device's own chain. Each receipt carries a sequence number and the hash of the one before it.</li>
      <li><strong>Public log head.</strong> Every 5 minutes, the newest receipt of each device's chain is published to the Avow registry at avowprotocol.dev. From then on, a missing or rewritten receipt no longer matches what was published.</li>
    </ol>

    <h2 id="receipt">What a receipt looks like</h2>
    <p>This is the content of one receipt (the signed JWS carries it). The <code>display</code> line is written for people, and the rest is for machines:</p>
    ${codeBlock(
      `{
  "v": "avow/0.2",
  "iss": "avow:connect.sharyx.ai:machine:<device id>",
  "log": "avow:connect.sharyx.ai:machine:<device id>",
  "seq": 42,
  "prev": "sha256:…hash of receipt 41…",
  "action": "device.set_output",
  "outcome": "done",
  "detail": { "intent": "voice_set_output", "parameters": { "output": "tv", "value": "mute" }, "…": "…" },
  "display": "the AI agent <agent name> asked to press Mute on the TV remote on Voice TV Remote: done and confirmed by the device."
}`,
      "json",
      "Receipt payload (shortened, example values)"
    )}
    <p>Refusals are recorded too. A command blocked by a policy gets <code>"outcome": "denied"</code>, and a repeated request gets <code>"outcome": "duplicate"</code>. A clean chain therefore also shows what the AI tried and was not allowed to do.</p>

    <h2 id="results">What it gives the team</h2>
    <ul>
      <li><strong>One record for every command</strong>, from voice, dashboard or API, in the same format.</li>
      <li><strong>Proof you can hand to someone else.</strong> A customer or auditor checks the receipts with the public key at <code>connect.sharyx.ai/.well-known/avow/jwks.json</code>. They do not need access to SharyX's servers or database.</li>
      <li><strong>Edits show up.</strong> Changing one receipt breaks its signature. Deleting one breaks the chain. Rewriting the whole chain no longer matches the head published on avowprotocol.dev.</li>
      <li><strong>Little code.</strong> Signing, chaining and publishing take one file of about 250 lines, using the standard <code>jose</code> library. The chain checks out with the Avow SDK's <code>verifyReceiptChain</code>.</li>
    </ul>

    <h2 id="check">Check it yourself</h2>
    <p>The board that works a TV by voice has its own receipt log. Its newest receipt was published to the Avow registry. Ask the registry:</p>
    ${codeBlock(
      `curl "https://avowprotocol.dev/api/v1/log-heads?log=${TV_LOG}"`,
      "bash",
      "Published log head"
    )}
    <p>The answer has the sequence number and hash of the newest receipt (at the time of writing it was past receipt 73). And here is SharyX Connect's public signing key:</p>
    ${codeBlock(`curl https://connect.sharyx.ai/.well-known/avow/jwks.json`, "bash", "Public key")}
    <p>Anyone holding a copy of those receipts can send them to <code>POST /api/v1/receipts/check</code> on the registry, or check them offline with the SDK, and see whether they match the published head.</p>

    <h2 id="not-yet">What it does not do yet</h2>
    <p>To be clear about the limits:</p>
    <ul>
      <li>SharyX Connect uses its own policies for permission today. The voice agent does not yet carry an Avow Grant, so the receipts prove what was recorded, not that the policy itself was right.</li>
      <li>The receipts are signed by SharyX Connect, not by the boards. A board's own signature on the result is a planned next step.</li>
      <li>Receipts are shared on request (the API needs a login). Only the log heads are public.</li>
    </ul>

    <h2 id="try">Use the same pattern</h2>
    <p>Anything that lets an AI act (a booking tool, a payment, a device, a browser) can issue receipts the same way:</p>
    ${codeBlock(
      `import { createReceipt, verifyReceiptChain } from "@avowprotocol/sdk";

// After each action: sign a receipt. Passing the previous receipt
// sets seq and prev for you, so the chain links itself.
const receipt = await createReceipt(
  { log, action: "device.set_output", outcome: "done", display },
  signer,
  previousReceipt,
);

// Later, anyone with the receipts and your public key:
const result = await verifyReceiptChain(receipts, { resolveKey });`,
      "js",
      "TypeScript"
    )}
    <p>Python agents can use <code>ActionGuard</code> from <code>pip install avowprotocol</code>, which checks each action against a grant and writes the receipt for you. Start at the <a href="/developers/">developer guide</a>, or see <a href="/use-cases/">more use cases</a>.</p>
  </article>
</div>
`;
  return page({
    path: CASE_CONNECT_PATH,
    title: "Case study: SharyX Connect, voice AI controlling hardware with signed receipts",
    description:
      "How SharyX Connect gives every voice-AI command to a real device a signed, chained Avow receipt, and publishes log heads so nobody can quietly remove one.",
    body,
    breadcrumbs: crumbs,
  });
}
