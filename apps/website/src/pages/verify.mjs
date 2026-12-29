import { page, esc, config } from "../layout.mjs";

export default function verifyPage(path) {
  const body = `
<div class="wrap">
  <div class="verify-page">
    <p class="eyebrow">Verify</p>
    <h1>Check a call or message</h1>
    <p class="lead" style="font-size:1.05rem">Did an AI agent give you a 6-digit code? Type it here to see who is contacting you, for whom, and why. No account needed.</p>

    <form class="verify-form" id="code-form" action="/v/" method="get" novalidate>
      <label for="code">Verify code</label>
      <input class="code-input" id="code" name="code" inputmode="numeric" autocomplete="off" pattern="[0-9 ]*" maxlength="9" placeholder="000 000" aria-describedby="code-hint" required>
      <p class="field-hint" id="code-hint">6 digits, as spoken on the call or shown in the message.</p>
      <button class="btn btn-primary" type="submit">Check</button>
      <a class="btn" id="try-demo" href="/v/?code=000000">Try a demo</a>
      <p class="field-hint">No code? The demo uses code 000 000 to show what a verified call looks like.</p>
      <details class="verify-alt" id="token-details">
        <summary>Paste an Avow token instead</summary>
        <label for="jws" class="sr-only">Avow token (JWS)</label>
        <textarea class="token-input" id="jws" name="jws" spellcheck="false" autocomplete="off" placeholder="eyJhbGciOiJFZERTQSIs…"></textarea>
        <p class="field-hint">A compact JWS (three parts separated by dots): an Agent Card, Intent, Grant, Envelope or Receipt.</p>
        <button class="btn" type="button" id="jws-submit">Check token</button>
      </details>
    </form>

    <noscript><p class="notice" style="margin-top:16px"><strong>JavaScript is off.</strong> This page needs JavaScript to ask the registry about a code. If you can't turn it on, treat the call as unverified: hang up and call the organisation on a number you already know.</p></noscript>

    <div class="result" id="result" role="region" aria-live="polite" aria-label="Verification result"></div>

    <section class="section" style="padding-top:2.5rem" aria-labelledby="tips-h">
      <h2 id="tips-h" style="margin-top:0">Stay safe, whatever the result</h2>
      <ul class="tips">
        <li><strong>A real result never asks you for anything.</strong> This page will never ask for a password, PIN, one-time code or payment.</li>
        <li><strong>The number matters.</strong> A verified result lists the numbers the agent may use. If the call came from a different number, treat it as unverified.</li>
        <li><strong>No code, or code doesn't match?</strong> Hang up and call the organisation on a number you already know, such as the one on your card, bill or their official website.</li>
        <li><strong>Want it to stop?</strong> Say “STOP” on the call or reply STOP to the message. Avow requires agents to honour it at once.</li>
      </ul>
      <p class="small muted" style="margin-top:1rem">Verify codes are issued by an Avow registry. Results show what the operator declared and what the registry checked (assurance level L0–L3). <a href="/how-it-works/#verification">How verification works</a>.</p>
    </section>
  </div>
</div>
`;

  return page({
    path,
    current: "/verify/",
    title: "Verify an AI call or message with a 6-digit code",
    // /v/ is the short link for the same page: point search engines at /verify/.
    canonicalPath: "/verify/",
    crumb: "Verify",
    description:
      "Enter the 6-digit Avow verify code from a call or message, or paste an Avow token, to see who is contacting you, for whom, why and what it may do.",
    body,
    head: `<meta name="avow-api-base" content="${esc(config.apiBase)}">`,
    scripts: ["/js/verify.js"],
  });
}
