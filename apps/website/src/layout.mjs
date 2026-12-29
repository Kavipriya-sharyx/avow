import { existsSync } from "node:fs";
import { escapeHtml, highlight } from "./markdown.mjs";

const publicDir = new URL("../public/", import.meta.url);

export const esc = escapeHtml;

export const config = {
  siteUrl: (process.env.AVOW_SITE_URL || "https://avowprotocol.dev").replace(/\/+$/, ""),
  // Base URL of the registry API used by the verify page. Empty = same origin.
  apiBase: (process.env.AVOW_API_BASE || "").replace(/\/+$/, ""),
  github: "https://github.com/avowprotocol",
  repo: "https://github.com/avowprotocol/avow",
  specVersion: "0.2",
  buildDate: new Date().toISOString().slice(0, 10),
  // AVOW_NOINDEX=1: pre-launch mode. Every page gets <meta name="robots" content="noindex">
  // and robots.txt disallows all crawlers. Unset (the default) = indexable.
  noindex: /^(1|true|yes)$/i.test(process.env.AVOW_NOINDEX || ""),
  org: {
    name: "Avow",
    description:
      "Avow is an open, Apache-2.0 trust protocol for AI agents, machines and the people they talk to: identity, intent, permission, security and accountability you can check.",
  },
};

// The short definition used on the home page, in llms.txt and in structured data.
// Keep it quotable: one paragraph, plain words, no marketing.
export const oneParagraph =
  "Avow is an open trust protocol for AI agents, published under the Apache-2.0 licence. It lets an AI agent or machine prove five things to whoever it contacts: who it is and who runs it (an Agent Card), why it is making contact and on what basis (an Intent), what it is allowed to do (a Grant), that the message was not forged or replayed (an Envelope), and what it actually did (a Receipt). Each object is a small JSON Web Signature signed with Ed25519, with keys published on the operator's own domain. On phone calls and messages, the agent gives a 6-digit verify code that anyone can check at avowprotocol.dev/v. Avow Core 0.2 is a public draft created by SharyX and developed in the open; it works alongside MCP, A2A, AP2 and STIR/SHAKEN rather than replacing them.";

export const nav = [
  { href: "/how-it-works/", label: "How it works" },
  { href: "/use-cases/", label: "Use cases" },
  { href: "/developers/", label: "Developers" },
  { href: "/spec/", label: "Spec" },
  { href: "/verify/", label: "Verify" },
  { href: "/blog/", label: "Blog" },
  { href: "/community/", label: "Community" },
  { href: "/about/", label: "About" },
];

// The mark: a seal ring with an "A" whose crossbar is a check.
export function logoMark(size = 28, title = "") {
  return `<svg class="logo-mark" width="${size}" height="${size}" viewBox="0 0 32 32" ${title ? `role="img" aria-label="${esc(title)}"` : 'aria-hidden="true"'} focusable="false"><circle cx="16" cy="16" r="14.25" fill="none" stroke="currentColor" stroke-width="2.5"/><path d="M9.2 23.2 16 8.6l6.8 14.6" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"/><path d="m12.1 18.3 2.6 2.5 5.3-5.2" fill="none" stroke="var(--accent)" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"/></svg>`;
}

export function wordmark() {
  return `<span class="wordmark">${logoMark(28)}<span class="wordmark-text">avow</span></span>`;
}

const themeBoot = `(function(){document.documentElement.classList.add("js");try{var t=localStorage.getItem("avow-theme");if(t==="light"||t==="dark")document.documentElement.setAttribute("data-theme",t)}catch(e){}})();`;

function header(current) {
  const links = nav
    .map(
      (n) =>
        `<li><a href="${n.href}"${current === n.href ? ' aria-current="page"' : ""}>${n.label}</a></li>`
    )
    .join("");
  return `<header class="site-header">
  <div class="wrap header-inner">
    <a class="brand" href="/" aria-label="Avow home">${wordmark()}<span class="badge-draft" title="Avow Core ${config.specVersion} is a draft">draft ${config.specVersion}</span></a>
    <button class="nav-toggle" type="button" aria-expanded="false" aria-controls="site-nav" hidden><span class="burger" aria-hidden="true"></span><span class="sr-only">Menu</span></button>
    <nav class="site-nav" id="site-nav" aria-label="Main">
      <ul class="nav-list">${links}<li><a href="${config.github}" rel="noopener">GitHub</a></li></ul>
    </nav>
    <button class="theme-toggle" type="button" aria-label="Switch colour theme" hidden>
      <svg width="18" height="18" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3a9 9 0 1 0 9 9 7 7 0 0 1-9-9z" fill="currentColor"/></svg>
    </button>
  </div>
</header>`;
}

function footer() {
  return `<footer class="site-footer">
  <div class="wrap footer-grid">
    <div>
      <a class="brand" href="/">${wordmark()}</a>
      <p class="muted small">An open trust protocol for AI agents, machines and the people they talk to. Avow Core ${config.specVersion} is a draft: expect changes before 1.0.</p>
      <p class="muted small">Apache-2.0. Created by SharyX, developed in the open by the Avow contributors.</p>
    </div>
    <nav aria-label="Protocol">
      <h2 class="footer-h">Protocol</h2>
      <ul>
        <li><a href="/how-it-works/">How it works</a></li>
        <li><a href="/spec/">Specification</a></li>
        <li><a href="/use-cases/">Use cases</a></li>
        <li><a href="/case-studies/sharyx-connect/">Case study: SharyX Connect</a></li>
        <li><a href="/verify/">Verify a call or message</a></li>
      </ul>
    </nav>
    <nav aria-label="Build">
      <h2 class="footer-h">Build</h2>
      <ul>
        <li><a href="/developers/">Developers</a></li>
        <li><a href="/playground/">Playground</a></li>
        <li><a href="/developers/#conformance">Conformance</a></li>
        <li><a href="/blog/">Blog</a> · <a href="/blog/feed.xml">Feed</a></li>
        <li><a href="${config.github}" rel="noopener">GitHub</a></li>
      </ul>
    </nav>
    <nav aria-label="Project">
      <h2 class="footer-h">Project</h2>
      <ul>
        <li><a href="/community/">Community &amp; governance</a></li>
        <li><a href="/community/#security">Report a vulnerability</a></li>
        <li><a href="/faq/">FAQ</a></li>
        <li><a href="/about/">About</a></li>
        <li><a href="/privacy/">Privacy</a></li>
      </ul>
    </nav>
  </div>
  <div class="wrap footer-bottom small muted">
    <span>No cookies and no third-party trackers. Anonymous page counts only: <a href="/privacy/">privacy</a>.</span>
    <span>Built ${config.buildDate}</span>
  </div>
</footer>`;
}

// JSON-LD helpers. Everything is serialised with "<" escaped so it is safe inside <script>.
export function ldScript(data) {
  return `<script type="application/ld+json">${JSON.stringify(data).replace(/</g, "\\u003c")}</script>`;
}

export function orgLd() {
  return {
    "@type": "Organization",
    "@id": `${config.siteUrl}/#org`,
    name: config.org.name,
    url: `${config.siteUrl}/`,
    logo: `${config.siteUrl}/apple-touch-icon.png`,
    description: config.org.description,
    sameAs: [config.github, config.repo, "https://www.npmjs.com/org/avowprotocol", "https://pypi.org/project/avowprotocol/"],
    founder: { "@type": "Organization", name: "SharyX", url: "https://sharyx.com" },
  };
}

/** BreadcrumbList from [{ name, path }], Home first. */
export function breadcrumbLd(trail) {
  return {
    "@context": "https://schema.org",
    "@type": "BreadcrumbList",
    itemListElement: trail.map((t, i) => ({
      "@type": "ListItem",
      position: i + 1,
      name: t.name,
      item: config.siteUrl + t.path,
    })),
  };
}

/** Visible breadcrumb trail (pairs with breadcrumbLd). */
export function breadcrumbNav(trail) {
  return `<nav class="crumbs small" aria-label="Breadcrumb"><ol>${trail
    .map((t, i) =>
      i === trail.length - 1
        ? `<li><span aria-current="page">${esc(t.name)}</span></li>`
        : `<li><a href="${t.path}">${esc(t.name)}</a></li>`
    )
    .join("")}</ol></nav>`;
}

/**
 * Wrap page content in the full HTML document.
 * opts: { path, title, description, body, current, scripts: [], head: "", bodyClass,
 *         ogType ("website" | "article"), image (site path of a 1200x630 PNG), imageAlt,
 *         jsonLd: [objects], breadcrumbs: [{ name, path }] (Home is added automatically),
 *         article: { published, modified, tags: [] },
 *         seoTitle (shorter <title>/og:title when the heading is long), canonicalPath (default path),
 *         robots (override, e.g. "noindex, follow"), pageType (schema.org WebPage subtype, default "WebPage") }
 */
export function page(opts) {
  let { image = "/og.png" } = opts;
  const {
    path, title, description, body, current = path, scripts = [], head = "", bodyClass = "",
    ogType = "website", imageAlt = "Avow: identity, intent, permission, security and accountability for AI agents",
    jsonLd = [], breadcrumbs = null, article = null, crumb = title,
    seoTitle = null, canonicalPath = path, robots = null, pageType = "WebPage",
  } = opts;
  const shown = seoTitle || title;
  const fullTitle = path === "/" ? shown : `${shown} · Avow`;
  const canonical = config.siteUrl + canonicalPath;
  // Each page can have its own share card at /og/pages/<slug>.png (scripts/og/render-pages.mjs).
  const slug = canonicalPath.replace(/^\/|\/$/g, "").replace(/\//g, "-") || "home";
  if (image === "/og.png" && path !== "/" && existsSync(new URL(`og/pages/${slug}.png`, publicDir))) image = `/og/pages/${slug}.png`;
  const altText = image.startsWith("/og/pages/") ? `${shown} · Avow` : imageAlt;
  const imageUrl = /^https?:/.test(image) ? image : config.siteUrl + image;
  const scriptTags = ["/js/site.js", "/js/hit.js", ...scripts]
    .map((s) => `<script src="${s}" defer></script>`)
    .join("\n");
  // Every page except home and 404 gets a BreadcrumbList; by default Home > this page.
  const crumbs = breadcrumbs || [{ name: crumb, path }];
  const trail = path !== "/" && path !== "/404.html" ? [{ name: "Home", path: "/" }, ...crumbs] : null;
  // A WebPage node on every real page (AEO/GEO): names the page, links it to the site and
  // organisation, and marks the heading and lead paragraph as "speakable" for voice assistants.
  const webPage = path === "/404.html" ? null : {
    "@context": "https://schema.org",
    "@type": pageType,
    "@id": canonical,
    url: canonical,
    name: fullTitle,
    description,
    inLanguage: "en-GB",
    isPartOf: { "@id": `${config.siteUrl}/#website` },
    publisher: { "@id": `${config.siteUrl}/#org` },
    primaryImageOfPage: { "@type": "ImageObject", url: imageUrl, width: 1200, height: 630 },
    speakable: { "@type": "SpeakableSpecification", cssSelector: ["h1", ".lead"] },
  };
  const ld = [...(webPage ? [webPage] : []), ...jsonLd, ...(trail ? [breadcrumbLd(trail)] : [])].map(ldScript).join("\n");
  const articleMeta = article
    ? [
        `<meta property="article:published_time" content="${esc(article.published)}">`,
        article.modified ? `<meta property="article:modified_time" content="${esc(article.modified)}">` : "",
        ...(article.tags || []).map((t) => `<meta property="article:tag" content="${esc(t)}">`),
      ].filter(Boolean).join("\n")
    : "";
  return `<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>${esc(fullTitle)}</title>
<meta name="description" content="${esc(description)}">
${config.noindex ? '<meta name="robots" content="noindex, nofollow">' : `<meta name="robots" content="${esc(robots || "index, follow, max-image-preview:large, max-snippet:-1")}">`}
<link rel="canonical" href="${canonical}">
<meta name="color-scheme" content="light dark">
<meta name="theme-color" content="#f7f6f2" media="(prefers-color-scheme: light)">
<meta name="theme-color" content="#0b1218" media="(prefers-color-scheme: dark)">
<link rel="icon" href="/favicon.svg" type="image/svg+xml">
<link rel="apple-touch-icon" href="/apple-touch-icon.png">
<link rel="alternate" type="application/atom+xml" title="Avow blog" href="/blog/feed.xml">
<meta property="og:type" content="${ogType}">
<meta property="og:site_name" content="Avow">
<meta property="og:locale" content="en_GB">
<meta property="og:title" content="${esc(fullTitle)}">
<meta property="og:description" content="${esc(description)}">
<meta property="og:url" content="${canonical}">
<meta property="og:image" content="${esc(imageUrl)}">
<meta property="og:image:type" content="image/png">
<meta property="og:image:width" content="1200">
<meta property="og:image:height" content="630">
<meta property="og:image:alt" content="${esc(altText)}">
${articleMeta}
<meta name="twitter:card" content="summary_large_image">
<meta name="twitter:title" content="${esc(fullTitle)}">
<meta name="twitter:description" content="${esc(description)}">
<meta name="twitter:image" content="${esc(imageUrl)}">
<meta name="twitter:image:alt" content="${esc(altText)}">
<link rel="stylesheet" href="/styles.css">
<script>${themeBoot}</script>
${ld}
${head}
${scriptTags}
</head>
<body${bodyClass ? ` class="${bodyClass}"` : ""}>
<a class="skip-link" href="#main">Skip to content</a>
${header(current)}
<main id="main" tabindex="-1">
${body}
</main>
${footer()}
</body>
</html>
`;
}

// Small helpers used by pages

export const pillars = [
  {
    key: "Identity",
    object: "Agent Card",
    typ: "avow-card+jwt",
    q: "Who is acting, and who stands behind it?",
    plain:
      "A signed card that names the agent or machine, says plainly that it is an AI, and names the operator that runs it and the organisation it works for, with every phone number and endpoint it uses.",
  },
  {
    key: "Intent",
    object: "Intent",
    typ: "avow-intent+jwt",
    q: "Why is it contacting me, for whom, on what basis?",
    plain:
      "Signed before any contact: who it is for, the purpose, the legal basis (you asked, you consented, a contract) and an idempotency key so the same lead never becomes two calls.",
  },
  {
    key: "Permission",
    object: "Grant",
    typ: "avow-grant+jwt",
    q: "What may it do, and who allowed it?",
    plain:
      "Scopes and limits signed by whoever gave permission: purposes, channels, hours, countries, money. Anything delegated can only get narrower, never wider.",
  },
  {
    key: "Security",
    object: "Envelope",
    typ: "avow-env+jwt",
    q: "Can this be forged, altered or replayed?",
    plain:
      "Wraps each message or action: binds it to the sender, intent and grant, hashes the exact body, and expires within minutes. A replayed envelope is rejected.",
  },
  {
    key: "Accountability",
    object: "Receipt",
    typ: "avow-receipt+jwt",
    q: "What did it actually do, and can it be proven later?",
    plain:
      "A signed record of every action attempted, allowed, denied or done, chained by hash so a missing or edited record shows. Recordings stay private; only their hashes are referenced.",
  },
];

export const directions = [
  {
    key: "agent-agent",
    label: "Agent ↔ agent",
    text: "Your travel agent books with an airline's agent. Each side checks who the other works for and what it was allowed to agree to.",
  },
  {
    key: "machine-agent",
    label: "Machine → agent",
    text: "A CRM hands a lead to a calling agent. The agent checks the lead really came from that CRM, on a real request, and that it isn't a duplicate.",
  },
  {
    key: "human-agent",
    label: "Human ↔ agent",
    text: "An AI calls you. It says it is an AI, who it works for and why, and gives a code you can check. You can also grant an agent narrow permissions yourself.",
  },
  {
    key: "machine-machine",
    label: "Machine ↔ machine",
    text: "A device or webhook calls an API. The receiver checks signature, scope, replay and duplicates, and both sides keep receipts.",
  },
];

export const directionLabel = Object.fromEntries(directions.map((d) => [d.key, d.label]));

export function jsonBlock(obj, label) {
  const text = typeof obj === "string" ? obj : JSON.stringify(obj, null, 2);
  return `<figure class="code">${label ? `<figcaption>${esc(label)}</figcaption>` : ""}<pre data-lang="json"><code class="language-json">${highlight(text, "json")}</code></pre></figure>`;
}

export function codeBlock(text, lang = "js", label = "") {
  return `<figure class="code">${label ? `<figcaption>${esc(label)}</figcaption>` : ""}<pre data-lang="${esc(lang)}"><code class="language-${esc(lang)}">${highlight(text.replace(/^\n+|\s+$/g, ""), lang)}</code></pre></figure>`;
}
