import { page, esc, directionLabel, directions } from "../layout.mjs";
import { slugify } from "../markdown.mjs";

function host(url) {
  try {
    return new URL(url).hostname.replace(/^www\./, "");
  } catch {
    return "";
  }
}

function link(url, text) {
  return `<a href="${esc(url)}" rel="noopener nofollow" target="_blank">${esc(text)}<span class="sr-only"> (opens in a new tab)</span></a>`;
}

export default function useCases({ usecases, regulations }) {
  const sectors = [...new Set(usecases.map((u) => u.sector))].sort();
  const regionsAll = [...new Set(usecases.flatMap((u) => u.regions))];

  const sectorChips = sectors
    .map((s) => `<button type="button" class="chip" data-filter="sector" data-value="${esc(slugify(s))}" aria-pressed="false">${esc(s)}</button>`)
    .join("");
  const dirChips = directions
    .map((d) => `<button type="button" class="chip" data-filter="direction" data-value="${d.key}" aria-pressed="false">${esc(d.label)}</button>`)
    .join("");

  const index = usecases
    .map((u) => `<li><a href="#${esc(u.id)}">${esc(u.title)}</a> <span class="muted small">· ${esc(u.sector)}</span></li>`)
    .join("\n");

  const articles = usecases
    .map((u, n) => {
      const facts = u.facts
        .map(
          (f) =>
            `<li>${esc(f.text)}<span class="src">Source: ${link(f.url, f.source || host(f.url))}</span></li>`
        )
        .join("\n");
      const regs = (u.regulation_notes || [])
        .map(
          (r) =>
            `<li><span class="region">${esc(r.region)}</span>${esc(r.text)} ${r.url ? link(r.url, host(r.url) || "source") : ""}</li>`
        )
        .join("\n");
      const flow = u.flow.map((s) => `<li>${esc(s)}</li>`).join("\n");
      const pills = u.pillars.map((p) => `<span class="tag">${esc(p)}</span>`).join("");
      return `<article class="uc" id="${esc(u.id)}" data-sector="${esc(slugify(u.sector))}" data-direction="${esc(u.directions.join(" "))}" aria-labelledby="${esc(u.id)}-h">
  <div class="uc-head">
    <span class="tag tag-plain">${String(n + 1).padStart(2, "0")}</span>
    <span class="tag tag-gold">${esc(u.sector)}</span>
    ${u.directions.map((d) => `<span class="tag tag-plain">${esc(directionLabel[d] || d)}</span>`).join("")}
    <span class="small muted">${esc(u.regions.join(" · "))}</span>
  </div>
  <h2 id="${esc(u.id)}-h"><a href="#${esc(u.id)}">${esc(u.title)}</a></h2>
  <div class="uc-cols">
    <div>
      <h3>The problem</h3>
      <p>${esc(u.problem)}</p>
      <h3>What we found</h3>
      <ul class="facts">${facts}</ul>
    </div>
    <div>
      <h3>Pillars</h3>
      <div class="pillchips">${pills}</div>
      <h3>The Avow flow</h3>
      <ol class="steps">${flow}</ol>
      ${regs ? `<h3>Regions &amp; regulation</h3><ul class="regs">${regs}</ul>` : ""}
    </div>
  </div>
  ${u.uncertain ? `<details class="caveat"><summary>Limits and what we couldn't verify</summary><p>${esc(u.uncertain)}</p></details>` : ""}
</article>`;
    })
    .join("\n");

  const regRows = regulations
    .map(
      (r) =>
        `<tr><th scope="row">${esc(r.region)}</th><td><strong>${esc(r.name)}</strong><br><span class="small">${esc(r.text)}</span>${r.uncertain ? `<br><span class="small muted">Note: ${esc(r.uncertain)}</span>` : ""}</td><td class="small">${link(r.url, host(r.url))}${r.secondary_url ? `<br>${link(r.secondary_url, host(r.secondary_url))}` : ""}</td></tr>`
    )
    .join("\n");

  const factCount = usecases.reduce((a, u) => a + u.facts.length, 0);

  const body = `
<header class="page-head">
  <div class="wrap">
    <p class="eyebrow">Use cases</p>
    <h1>${usecases.length} places trust breaks today, and how Avow would fix it</h1>
    <p class="lead">From deepfake bank calls in Hong Kong to SMS pumping on login pages, lead hand-offs that ring you five times, and AI agents that pay. Each case starts from a real problem, with sources, then shows the Avow flow step by step.</p>
    <p class="notice"><strong>How to read this page.</strong> Facts and figures come from the linked sources (${factCount} cited facts, checked ${"December 2026"}). The Avow flows are illustrations of how the <a href="/spec/">0.1 draft</a> could be applied; Avow is not yet adopted by, or endorsed by, any of the organisations, regulators or standards bodies mentioned. Each case lists its limits. Nothing here is legal advice.</p>
  </div>
</header>

<div class="filters" id="filters" hidden>
  <div class="wrap">
    <div class="filter-row" role="group" aria-label="Filter by sector">
      <span class="filter-label">Sector</span>
      <button type="button" class="chip" data-filter="sector" data-value="" aria-pressed="true">All</button>${sectorChips}
    </div>
    <div class="filter-row" role="group" aria-label="Filter by direction">
      <span class="filter-label">Direction</span>
      <button type="button" class="chip" data-filter="direction" data-value="" aria-pressed="true">All</button>${dirChips}
    </div>
    <p class="filter-status" id="filter-status" role="status" aria-live="polite"></p>
  </div>
</div>

<div class="wrap">
  <p class="notice" style="margin-top:2rem"><strong>In production:</strong> a voice AI that switches real hardware, with a signed Avow receipt for every command. <a href="/case-studies/sharyx-connect/">Read the SharyX Connect case study</a>.</p>
  <details class="section" style="padding-top:2rem" id="index">
    <summary><strong>All ${usecases.length} use cases</strong> <span class="muted">(index)</span></summary>
    <ol class="uc-index">${index}</ol>
  </details>

  <div class="uc-list" id="uc-list">
${articles}
    <p class="empty-state" id="uc-empty" hidden>No use case matches both filters. <button type="button" class="btn" id="uc-reset">Show all</button></p>
  </div>

  <section class="section" id="regulation" aria-labelledby="reg-h">
    <div class="section-head">
      <p class="eyebrow">Cross-cutting rules</p>
      <h2 id="reg-h">The rules that shape AI contact, by region</h2>
      <p class="muted">Rules that come up across many of the cases above. Avow doesn't make anyone compliant by itself; it makes the facts a regulator asks about (was it disclosed as AI, on what basis, when, how often, what was done) recorded and checkable.</p>
    </div>
    <div class="table-wrap"><table>
      <thead><tr><th scope="col">Region</th><th scope="col">Rule</th><th scope="col">Source</th></tr></thead>
      <tbody>${regRows}</tbody>
    </table></div>
  </section>

  <section class="section">
    <div class="card">
      <h2 style="margin-top:0">Have a use case we missed?</h2>
      <p>Open an issue with the label <code>use-case</code>: who talks to whom, what could go wrong, and which laws apply where you are. Lawyers, policy people and operators are as welcome as developers. Corrections to any fact on this page are welcome too.</p>
      <div class="btn-row"><a class="btn btn-primary" href="https://github.com/avowprotocol/avow/issues" rel="noopener">Propose a use case</a><a class="btn" href="/community/">How to contribute</a></div>
    </div>
  </section>
</div>
`;

  return page({
    path: "/use-cases/",
    title: "Use cases: AI agent trust by industry",
    pageType: "CollectionPage",
    crumb: "Use cases",
    description: `${usecases.length} sourced use cases for Avow in banking, healthcare, government, elections, commerce, telecom and travel, with the Avow flow and regulation notes.`,
    body,
    scripts: ["/js/usecases.js"],
  });
}
