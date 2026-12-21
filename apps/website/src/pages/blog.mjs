import { page, esc, config, breadcrumbNav, orgLd } from "../layout.mjs";
import { renderMarkdown } from "../markdown.mjs";

export const AUTHOR = "The Avow team";
const WORDS_PER_MINUTE = 220;

/**
 * Parse a post file: front matter between "---" lines (key: value, split on the first ": "),
 * then Markdown. Required keys: title, description, date (YYYY-MM-DD), tags (comma list).
 * Optional: updated (YYYY-MM-DD), image (site path of a 1200x630 PNG), seo_title (shorter <title> when the title is long).
 */
export function parsePost(slug, source) {
  const m = source.replace(/\r\n/g, "\n").match(/^---\n([\s\S]*?)\n---\n([\s\S]*)$/);
  if (!m) throw new Error(`blog/${slug}: missing front matter`);
  const meta = {};
  for (const line of m[1].split("\n")) {
    if (!line.trim()) continue;
    const i = line.indexOf(":");
    if (i < 0) throw new Error(`blog/${slug}: bad front matter line ${JSON.stringify(line)}`);
    let value = line.slice(i + 1).trim();
    if (/^(["']).*\1$/.test(value)) value = value.slice(1, -1);
    meta[line.slice(0, i).trim()] = value;
  }
  for (const k of ["title", "description", "date", "tags"]) {
    if (!meta[k]) throw new Error(`blog/${slug}: front matter needs "${k}"`);
  }
  if (!/^\d{4}-\d{2}-\d{2}$/.test(meta.date)) throw new Error(`blog/${slug}: date must be YYYY-MM-DD`);
  if (meta.updated && !/^\d{4}-\d{2}-\d{2}$/.test(meta.updated)) throw new Error(`blog/${slug}: updated must be YYYY-MM-DD`);
  const markdown = m[2].trim() + "\n";
  if (/^#\s/m.test(markdown.replace(/```[\s\S]*?```/g, ""))) throw new Error(`blog/${slug}: use ## and ### only; the title is the <h1>`);
  const words = markdown.replace(/```[\s\S]*?```/g, " ").split(/\s+/).filter(Boolean).length;
  const { html, headings } = renderMarkdown(markdown);
  return {
    slug,
    path: `/blog/${slug}/`,
    title: meta.title,
    seoTitle: meta.seo_title || null,
    description: meta.description,
    date: meta.date,
    updated: meta.updated || meta.date,
    tags: meta.tags.split(",").map((t) => t.trim()).filter(Boolean),
    image: meta.image || null,
    markdown,
    html,
    headings,
    words,
    minutes: Math.max(1, Math.round(words / WORDS_PER_MINUTE)),
  };
}

/** Newest first; ties broken by title. */
export function sortPosts(posts) {
  return [...posts].sort((a, b) => b.date.localeCompare(a.date) || a.title.localeCompare(b.title));
}

/** Up to n posts sharing the most tags, then the nearest in date. */
export function relatedPosts(post, posts, n = 3) {
  const t = new Set(post.tags);
  return posts
    .filter((p) => p.slug !== post.slug)
    .map((p) => ({
      p,
      shared: p.tags.filter((x) => t.has(x)).length,
      gap: Math.abs(Date.parse(p.date) - Date.parse(post.date)),
    }))
    .sort((a, b) => b.shared - a.shared || a.gap - b.gap)
    .slice(0, n)
    .map((x) => x.p);
}

export function formatDate(iso) {
  return new Date(`${iso}T00:00:00Z`).toLocaleDateString("en-GB", { day: "numeric", month: "long", year: "numeric", timeZone: "UTC" });
}

const tagList = (tags) => `<ul class="tags" aria-label="Tags">${tags.map((t) => `<li class="tag tag-plain">${esc(t)}</li>`).join("")}</ul>`;

function postCard(p, headingLevel = 2) {
  const h = `h${headingLevel}`;
  return `<li><article class="card">
  <time datetime="${p.date}">${formatDate(p.date)}</time> <span class="small muted">· ${p.minutes} min read</span>
  <${h} style="margin:.4rem 0 .5rem;font-size:1.25rem"><a href="${p.path}">${esc(p.title)}</a></${h}>
  <p class="muted">${esc(p.description)}</p>
  ${tagList(p.tags)}
</article></li>`;
}

const imageFor = (p, hasImage) => p.image || (hasImage(`/og/blog/${p.slug}.png`) ? `/og/blog/${p.slug}.png` : "/og.png");

export function blogIndex(posts, { hasImage }) {
  const crumbs = [{ name: "Blog", path: "/blog/" }];
  const body = `
<header class="page-head">
  <div class="wrap">
    ${breadcrumbNav([{ name: "Home", path: "/" }, ...crumbs])}
    <p class="eyebrow">Blog</p>
    <h1>Avow blog</h1>
    <p class="lead">Plain-language explainers and developer guides on AI agent identity, verify codes for calls and messages, permissions and receipts.</p>
    <p class="small"><a href="/blog/feed.xml">Subscribe with the Atom feed</a></p>
  </div>
</header>
<div class="wrap">
  <section class="section" aria-label="Posts">
    <ol class="post-list">
${posts.map((p) => postCard(p)).join("\n")}
    </ol>
  </section>
</div>
`;
  return page({
    path: "/blog/",
    title: "Blog: AI agent trust and developer guides",
    pageType: "CollectionPage",
    description:
      "How to check if an AI call is genuine, the five questions every AI agent should answer, how Avow fits with MCP, A2A and AP2, and SDK guides.",
    body,
    breadcrumbs: crumbs,
    jsonLd: [
      {
        "@context": "https://schema.org",
        "@type": "Blog",
        name: "Avow blog",
        url: `${config.siteUrl}/blog/`,
        publisher: orgLd(),
        blogPost: posts.map((p) => ({
          "@type": "BlogPosting",
          headline: p.title,
          url: config.siteUrl + p.path,
          datePublished: p.date,
          image: config.siteUrl + imageFor(p, hasImage),
        })),
      },
    ],
  });
}

export function blogPost(post, posts, { hasImage }) {
  const related = relatedPosts(post, posts);
  const image = imageFor(post, hasImage);
  const crumbs = [
    { name: "Blog", path: "/blog/" },
    { name: post.title, path: post.path },
  ];
  const body = `
<header class="page-head">
  <div class="wrap">
    ${breadcrumbNav([{ name: "Home", path: "/" }, ...crumbs])}
    <p class="eyebrow">Blog</p>
    <h1>${esc(post.title)}</h1>
    <p class="post-meta">
      <span>By ${AUTHOR}</span>
      <time datetime="${post.date}">${formatDate(post.date)}</time>
      ${post.updated !== post.date ? `<span>Updated <time datetime="${post.updated}">${formatDate(post.updated)}</time></span>` : ""}
      <span>${post.minutes} min read</span>
    </p>
    ${tagList(post.tags)}
  </div>
</header>
<div class="wrap">
  <article class="post">
${post.html}
    <aside class="cta-band post-cta" aria-label="Next steps">
      <div>
        <h2 style="margin-top:0">Try Avow</h2>
        <p>Read the code and the draft spec on GitHub, or check a call or message with its 6-digit code.</p>
      </div>
      <div class="btn-row">
        <a class="btn btn-primary" href="${config.repo}" rel="noopener">Avow on GitHub</a>
        <a class="btn" href="/v/">Verify a code</a>
      </div>
    </aside>
  </article>
  ${
    related.length
      ? `<section class="section" aria-labelledby="related-h" style="padding-top:0">
    <h2 id="related-h">Related posts</h2>
    <ol class="post-list grid grid-3">
${related.map((p) => postCard(p, 3)).join("\n")}
    </ol>
  </section>`
      : ""
  }
</div>
`;
  return page({
    path: post.path,
    current: "/blog/",
    title: post.title,
    seoTitle: post.seoTitle,
    description: post.description,
    body,
    ogType: "article",
    image,
    imageAlt: post.title,
    breadcrumbs: crumbs,
    article: { published: post.date, modified: post.updated, tags: post.tags },
    jsonLd: [
      {
        "@context": "https://schema.org",
        "@type": "BlogPosting",
        headline: post.title,
        description: post.description,
        url: config.siteUrl + post.path,
        mainEntityOfPage: { "@type": "WebPage", "@id": config.siteUrl + post.path },
        datePublished: post.date,
        dateModified: post.updated,
        image: config.siteUrl + image,
        author: { "@type": "Organization", name: AUTHOR, url: `${config.siteUrl}/about/` },
        publisher: orgLd(),
        keywords: post.tags.join(", "),
        wordCount: post.words,
        timeRequired: `PT${post.minutes}M`,
        inLanguage: "en",
        isPartOf: { "@type": "Blog", name: "Avow blog", url: `${config.siteUrl}/blog/` },
      },
    ],
  });
}

/** Atom feed (RFC 4287) with full content; relative links resolve against xml:base. */
export function atomFeed(posts) {
  const x = (s) => esc(s).replace(/'/g, "&apos;");
  const updated = posts.reduce((m, p) => (p.updated > m ? p.updated : m), "1970-01-01");
  const entries = posts
    .map(
      (p) => `  <entry>
    <id>${x(config.siteUrl + p.path)}</id>
    <title>${x(p.title)}</title>
    <link rel="alternate" type="text/html" href="${x(config.siteUrl + p.path)}"/>
    <published>${p.date}T00:00:00Z</published>
    <updated>${p.updated}T00:00:00Z</updated>
    <author><name>${AUTHOR}</name></author>
${p.tags.map((t) => `    <category term="${x(t)}"/>`).join("\n")}
    <summary>${x(p.description)}</summary>
    <content type="html" xml:base="${x(config.siteUrl + p.path)}">${x(p.html)}</content>
  </entry>`
    )
    .join("\n");
  return `<?xml version="1.0" encoding="utf-8"?>
<feed xmlns="http://www.w3.org/2005/Atom" xml:lang="en" xml:base="${x(config.siteUrl)}/">
  <id>${x(config.siteUrl)}/blog/</id>
  <title>Avow blog</title>
  <subtitle>Open trust protocol for AI agents: identity, intent, permission, security and accountability.</subtitle>
  <link rel="self" type="application/atom+xml" href="${x(config.siteUrl)}/blog/feed.xml"/>
  <link rel="alternate" type="text/html" href="${x(config.siteUrl)}/blog/"/>
  <updated>${updated}T00:00:00Z</updated>
  <author><name>${AUTHOR}</name></author>
  <rights>Apache-2.0</rights>
  <icon>${x(config.siteUrl)}/apple-touch-icon.png</icon>
${entries}
</feed>
`;
}
