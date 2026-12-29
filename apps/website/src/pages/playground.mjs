import { page, breadcrumbNav, config } from "../layout.mjs";

export const PLAYGROUND_PATH = "/playground/";

// Page-only styles: kept here so the shared stylesheet does not grow for one page.
const style = `<style>
.pg-section { padding: 2rem 0; border-top: 1px solid var(--line); }
.pg-section:first-of-type { border-top: 0; }
.pg-section h2 { margin-top: 0; }
.pg-keys { border: 1px solid var(--line); border-radius: var(--radius); padding: 12px 16px; margin: 1rem 0; }
.pg-keys legend { font-weight: 600; padding: 0 6px; }
.pg-keys label { display: block; margin: 6px 0; }
.pg-result:focus, .pg-chain-result:focus { outline: none; }
.pg-verdict { border: 2px solid var(--line-2); border-radius: var(--radius); padding: 12px 16px; margin-top: 1rem; background: var(--surface); }
.pg-verdict.pg-ok { border-color: var(--accent-line); }
.pg-verdict.pg-bad { border-color: var(--bad); }
.pg-verdict-head { font-weight: 700; margin: 0 0 .5rem; }
.pg-ok > .pg-verdict-head, li.pg-ok strong, td.pg-ok { color: var(--accent); }
.pg-bad > .pg-verdict-head, li.pg-bad strong, td.pg-bad, p.pg-bad { color: var(--bad); }
.pg-warn > .pg-verdict-head, li.pg-warn strong, td.pg-warn, p.pg-warn { color: var(--gold); }
.pg-steps { margin: 0; padding-left: 1.2rem; }
.pg-steps li { margin: 4px 0; }
.pg-decoded { display: grid; grid-template-columns: repeat(auto-fit, minmax(280px, 1fr)); gap: 12px; margin-top: 1rem; }
.pg-decoded h3 { font-size: 1rem; margin: 0 0 .4rem; }
.pg-json { max-height: 420px; overflow: auto; margin: 0; }
.pg-sample-list { list-style: none; padding: 0; margin: 1rem 0; }
.pg-sample-list li { margin: 0 0 12px; }
.pg-tok { display: block; margin-top: 4px; font-size: .75rem; word-break: break-all; max-height: 3.2em; overflow: hidden; color: var(--muted); }
.btn.pg-small { padding: 2px 10px; font-size: .85rem; min-height: 0; }
.pg-table { width: 100%; border-collapse: collapse; margin-top: .5rem; }
.pg-table th, .pg-table td { text-align: left; padding: 4px 8px; border-bottom: 1px solid var(--line); }
.pg-note { margin: .5rem 0 0; }
</style>`;

export default function playground() {
  const crumbs = [{ name: "Playground", path: PLAYGROUND_PATH }];
  const body = `
<header class="page-head">
  <div class="wrap">
    ${breadcrumbNav([{ name: "Home", path: "/" }, ...crumbs])}
    <p class="eyebrow">Developers · Playground</p>
    <h1>Try Avow in your browser</h1>
    <p class="lead">Make signed Avow objects, check any Avow token, change one and watch the check fail, and check a chain of receipts. Nothing to install. Everything runs on this page: keys and tokens never leave your browser.</p>
  </div>
</header>
<div class="wrap">
  <noscript><p class="notice"><strong>JavaScript is off.</strong> The playground signs and checks tokens with your browser's built-in crypto, so it needs JavaScript.</p></noscript>

  <section class="pg-section" aria-labelledby="pg-make-h">
    <h2 id="pg-make-h">1. Make a sample</h2>
    <p>This makes two new Ed25519 keys in your browser: one for a clinic and one for its booking agent. The clinic signs an <strong>Agent Card</strong> (who the agent is) and a <strong>Grant</strong> (what it may do). The agent signs an <strong>Intent</strong> (why it is calling) and three <strong>Receipts</strong> (what happened). The third receipt records a payment the grant did not allow, so it says "denied".</p>
    <div class="btn-row">
      <button class="btn btn-primary" type="button" id="pg-make">Make a sample</button>
      <button class="btn" type="button" id="pg-tamper" hidden>Tamper with Receipt 3</button>
    </div>
    <p class="field-hint" id="pg-sample-status" role="status" aria-live="polite"></p>
    <div id="pg-sample"></div>
  </section>

  <section class="pg-section" id="pg-check" aria-labelledby="pg-check-h">
    <h2 id="pg-check-h">2. Check a token</h2>
    <p>Paste any Avow token: an Agent Card, Intent, Grant, Envelope or Receipt. It is a "compact JWS": three parts separated by dots, starting with <code>eyJ</code>.</p>
    <label for="pg-token"><strong>Token</strong></label>
    <textarea class="token-input" id="pg-token" spellcheck="false" autocomplete="off" placeholder="eyJhbGciOiJFZERTQSIs…"></textarea>
    <p class="field-hint pg-note" id="pg-token-note" hidden></p>

    <fieldset class="pg-keys">
      <legend>Where do the public keys come from?</legend>
      <label><input type="radio" name="pg-keys" value="fetch" id="pg-keys-fetch" checked> From the signer's website: <code>https://&lt;domain&gt;/.well-known/avow/jwks.json</code> (the domain comes from the signer's Avow ID)</label>
      <label><input type="radio" name="pg-keys" value="sample" id="pg-keys-sample"> The sample keys made above</label>
      <label><input type="radio" name="pg-keys" value="paste" id="pg-keys-paste"> Paste keys</label>
      <div id="pg-jwks-wrap" hidden>
        <label for="pg-jwks" class="sr-only">Public keys (JWK set)</label>
        <textarea class="token-input" id="pg-jwks" spellcheck="false" autocomplete="off" placeholder='{"keys": [{"kty": "OKP", "crv": "Ed25519", "x": "…", "kid": "…"}]}'></textarea>
        <p class="field-hint">A jwks.json file, or the <code>keys</code> of an Agent Card. Only trust card keys after the card itself checks out with the operator's website keys.</p>
      </div>
      <p class="field-hint">Some websites do not let other sites read their key file (no CORS header). If the fetch fails, open the link yourself and paste the text.</p>
    </fieldset>
    <button class="btn btn-primary" type="button" id="pg-run">Check token</button>
    <div class="pg-result" id="pg-result" tabindex="-1" role="region" aria-live="polite" aria-label="Token check result"></div>
  </section>

  <section class="pg-section" aria-labelledby="pg-chain-h">
    <h2 id="pg-chain-h">3. Check a receipt chain</h2>
    <p>Each receipt has a number (<code>seq</code>) and the hash of the receipt before it (<code>prev</code>). So if someone deletes, changes or reorders a receipt, the chain breaks. Paste receipts from one log, oldest first, one per line. The keys come from the choice in step 2.</p>
    <label for="pg-chain"><strong>Receipts</strong> (one per line)</label>
    <textarea class="token-input" id="pg-chain" spellcheck="false" autocomplete="off" placeholder="eyJ…&#10;eyJ…&#10;eyJ…"></textarea>
    <p class="field-hint pg-note" id="pg-chain-note" hidden></p>
    <div class="btn-row">
      <button class="btn btn-primary" type="button" id="pg-chain-run">Check chain</button>
      <button class="btn" type="button" id="pg-sample-chain" disabled>Use the sample receipts</button>
      <button class="btn" type="button" id="pg-sample-chain-broken" disabled>Sample with one receipt removed</button>
    </div>
    <div class="pg-chain-result" id="pg-chain-result" tabindex="-1" role="region" aria-live="polite" aria-label="Receipt chain result"></div>
  </section>

  <section class="pg-section" aria-labelledby="pg-next-h">
    <h2 id="pg-next-h">Next steps</h2>
    <p>This page checks signatures, signers, versions, times and receipt chains, with the same rules as the SDK. In your own app, use the SDK: it also checks every field, grant chains, scopes, limits and revocations.</p>
    <ul>
      <li><a href="/developers/">Developer guide</a>: <code>npm install @avowprotocol/sdk</code> or <code>pip install avowprotocol</code></li>
      <li><a href="/spec/">The specification</a> (§3 objects and signatures, §8 receipts)</li>
      <li><a href="/ext/a2a/v1/">Avow for A2A</a> and the <a href="${config.repo}/tree/main/examples/a2a-booking" rel="noopener">two-agent example</a></li>
      <li>Checking a phone call or message as a person? Use the <a href="/verify/">verify page</a>.</li>
    </ul>
  </section>
</div>
`;
  return page({
    path: PLAYGROUND_PATH,
    title: "Avow playground: sign and check tokens in your browser",
    seoTitle: "Avow playground",
    description:
      "Make signed Avow Agent Cards, Grants, Intents and Receipts in your browser, check any Avow token, tamper with one, and verify a receipt chain. Nothing to install.",
    body,
    breadcrumbs: crumbs,
    head: style,
    scripts: ["/js/playground.js"],
  });
}
