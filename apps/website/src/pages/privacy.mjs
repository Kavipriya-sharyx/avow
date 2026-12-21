import { page, breadcrumbNav } from "../layout.mjs";

export default function privacy() {
  const crumbs = [{ name: "Privacy", path: "/privacy/" }];
  const body = `
<header class="page-head">
  <div class="wrap">
    ${breadcrumbNav([{ name: "Home", path: "/" }, ...crumbs])}
    <p class="eyebrow">Privacy</p>
    <h1>Privacy on avowprotocol.dev</h1>
    <p class="lead">This site sets no cookies and uses no third-party trackers. It counts page views anonymously, and it skips even that when your browser asks it not to.</p>
  </div>
</header>
<div class="wrap">
  <article class="post">
    <h2 id="counted">What is counted</h2>
    <p>Each page loads a small script, <a href="/js/hit.js"><code>/js/hit.js</code></a> (under 1 KB, readable in full), that sends one request to <code>/api/v1/hit</code> with three things:</p>
    <ul>
      <li><strong>the path</strong> of the page you opened, for example <code>/faq/</code> (no query string, no fragment);</li>
      <li><strong>the referrer</strong>, the page that linked to it, as your browser reports it;</li>
      <li><strong>a two-letter language code</strong> from your browser settings, for example <code>en</code>.</li>
    </ul>
    <p>We use these counts to see which pages are read and how people find the site. That's all.</p>

    <h2 id="not-collected">What is not collected</h2>
    <ul>
      <li><strong>No cookies</strong>, no local storage and no identifiers of any kind are set for counting. The only thing stored in your browser is your colour-theme choice, if you change it.</li>
      <li><strong>No IP addresses are stored</strong> with page counts.</li>
      <li><strong>No fingerprinting</strong>, no cross-site tracking, no advertising or analytics companies, no external fonts or scripts.</li>
      <li>We cannot tell one visitor from another, so we cannot build a profile of you.</li>
    </ul>

    <h2 id="dnt">Do Not Track and Global Privacy Control</h2>
    <p>If your browser sends <strong>Do Not Track</strong> or <strong>Global Privacy Control</strong>, the script sends nothing at all. If JavaScript is off, nothing is sent either.</p>

    <h2 id="logs">Server logs</h2>
    <p>Like any web server, ours keeps short-lived technical logs (time, requested URL, status) to keep the service running and to stop abuse. They are not used for analytics or shared with anyone.</p>

    <h2 id="verify">The verify page</h2>
    <p>When you check a code or token on the <a href="/verify/">verify page</a>, the code or token you enter is sent to the Avow registry to look it up, and nothing else. The registry stores phone numbers only as salted hashes, never shows a full number, and deletes intents 90 days after they expire. See <a href="/spec/#12-privacy">spec §12 Privacy</a> for the protocol's privacy rules.</p>

    <h2 id="contact">Questions</h2>
    <p>Open an issue or discussion on <a href="https://github.com/avowprotocol/avow" rel="noopener">GitHub</a>. For security matters, follow <a href="/community/#security">how to report a vulnerability</a>.</p>
  </article>
</div>
`;
  return page({
    path: "/privacy/",
    title: "Privacy policy",
    description:
      "avowprotocol.dev sets no cookies and no third-party trackers. It counts page views anonymously, stores no IP addresses and respects Do Not Track.",
    body,
    breadcrumbs: crumbs,
  });
}
