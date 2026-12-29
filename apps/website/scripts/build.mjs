// Build the Avow website into dist/.
//   npm run build
// Environment:
//   AVOW_SITE_URL  canonical origin for links, OG tags and sitemap (default https://avowprotocol.dev)
//   AVOW_API_BASE  registry API base for the verify page (default: same origin)
//   AVOW_NOINDEX   set to 1 before launch: every page gets <meta name="robots" content="noindex, nofollow">
//                  and robots.txt disallows all crawlers. Unset (default) = indexable, AI crawlers welcome.
// Blog posts are Markdown files with front matter in src/blog/<slug>.md (see src/pages/blog.mjs).
import { readFileSync, writeFileSync, mkdirSync, rmSync, cpSync, existsSync, readdirSync } from "node:fs";
import { execFileSync } from "node:child_process";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const root = resolve(here, "..");
const dist = join(root, "dist");
const specRel = "spec/avow-core-0.2.md";
const specFile = resolve(root, "../..", specRel);

export async function build({ quiet = false } = {}) {
  const started = Date.now();
  // Fresh imports each time so `npm run dev` picks up edits.
  const bust = `?t=${started}`;
  const imp = (p) => import(new URL(p, import.meta.url).href + bust);
  const { config, page, esc } = await imp("../src/layout.mjs");
  const home = (await imp("../src/pages/home.mjs")).default;
  const how = (await imp("../src/pages/how.mjs")).default;
  const useCases = (await imp("../src/pages/usecases.mjs")).default;
  const developers = (await imp("../src/pages/developers.mjs")).default;
  const spec = (await imp("../src/pages/spec.mjs")).default;
  const verify = (await imp("../src/pages/verify.mjs")).default;
  const community = (await imp("../src/pages/community.mjs")).default;
  const about = (await imp("../src/pages/about.mjs")).default;
  const faqMod = await imp("../src/pages/faq.mjs");
  const privacy = (await imp("../src/pages/privacy.mjs")).default;
  const a2aExtension = (await imp("../src/pages/a2a-extension.mjs")).default;
  const playground = (await imp("../src/pages/playground.mjs")).default;
  const caseConnect = (await imp("../src/pages/case-sharyx-connect.mjs")).default;
  const blog = await imp("../src/pages/blog.mjs");
  const { oneParagraph, pillars } = await imp("../src/layout.mjs");

  const readJson = (p) => JSON.parse(readFileSync(join(root, p), "utf8"));
  const usecases = readJson("src/data/usecases.json");
  const regulations = readJson("src/data/regulations.json");
  if (!existsSync(specFile)) throw new Error(`Spec not found at ${specFile}`);
  const specSource = readFileSync(specFile, "utf8");

  // Blog posts
  const blogDir = join(root, "src/blog");
  const hasImage = (p) => existsSync(join(root, "public", p));
  const posts = blog.sortPosts(
    (existsSync(blogDir) ? readdirSync(blogDir) : [])
      .filter((f) => f.endsWith(".md"))
      .map((f) => blog.parsePost(f.slice(0, -3), readFileSync(join(blogDir, f), "utf8")))
  );

  rmSync(dist, { recursive: true, force: true });
  mkdirSync(dist, { recursive: true });
  cpSync(join(root, "public"), dist, { recursive: true });

  const pages = [
    ["/", home({ useCaseCount: usecases.length })],
    ["/how-it-works/", how()],
    ["/use-cases/", useCases({ usecases, regulations })],
    ["/developers/", developers()],
    ["/spec/", spec({ specSource, specPath: specRel })],
    ["/verify/", verify("/verify/")],
    ["/v/", verify("/v/")],
    ["/community/", community()],
    ["/about/", about()],
    ["/faq/", faqMod.default()],
    ["/privacy/", privacy()],
    ["/ext/a2a/v1/", a2aExtension()],
    ["/playground/", playground()],
    ["/case-studies/sharyx-connect/", caseConnect()],
    ["/blog/", blog.blogIndex(posts, { hasImage })],
    ...posts.map((p) => [p.path, blog.blogPost(p, posts, { hasImage })]),
  ];

  for (const [path, html] of pages) {
    const dir = join(dist, path);
    mkdirSync(dir, { recursive: true });
    writeFileSync(join(dir, "index.html"), html);
  }

  // 404
  writeFileSync(
    join(dist, "404.html"),
    page({
      path: "/404.html",
      current: "",
      robots: "noindex, follow",
      title: "Page not found",
      description: "This page does not exist on avowprotocol.dev. Check a call at the verify page or go back to the Avow home page.",
      body: `<div class="wrap notfound"><p class="eyebrow">404</p><h1>Nothing signed here.</h1><p class="lead" style="margin-inline:auto">This page doesn't exist. If you were checking a call, go to the <a href="/v/">verify page</a>.</p><div class="btn-row" style="justify-content:center"><a class="btn btn-primary" href="/">Home</a><a class="btn" href="/spec/">Spec</a></div></div>`,
    })
  );

  // sitemap.xml: lastmod is the date the page's source last changed in git (or today when
  // uncommitted); posts use their `updated` date. The /v/ alias of /verify/ is left out.
  const gitDate = (...files) => {
    try {
      const out = execFileSync("git", ["log", "-1", "--format=%cs", "--", ...files], { cwd: root, encoding: "utf8", stdio: ["ignore", "pipe", "ignore"] }).trim();
      const dirty = execFileSync("git", ["status", "--porcelain", "--", ...files], { cwd: root, encoding: "utf8", stdio: ["ignore", "pipe", "ignore"] }).trim();
      return dirty || !out ? config.buildDate : out;
    } catch {
      return config.buildDate;
    }
  };
  const shared = ["src/layout.mjs"];
  const sources = {
    "/": ["src/pages/home.mjs"],
    "/how-it-works/": ["src/pages/how.mjs"],
    "/use-cases/": ["src/pages/usecases.mjs", "src/data"],
    "/developers/": ["src/pages/developers.mjs"],
    "/spec/": ["src/pages/spec.mjs", specFile],
    "/verify/": ["src/pages/verify.mjs"],
    "/community/": ["src/pages/community.mjs"],
    "/about/": ["src/pages/about.mjs"],
    "/faq/": ["src/pages/faq.mjs"],
    "/privacy/": ["src/pages/privacy.mjs"],
    "/ext/a2a/v1/": ["src/pages/a2a-extension.mjs"],
    "/playground/": ["src/pages/playground.mjs", "public/js/playground.js"],
    "/case-studies/sharyx-connect/": ["src/pages/case-sharyx-connect.mjs"],
    "/blog/": ["src/pages/blog.mjs", "src/blog"],
  };
  const postByPath = new Map(posts.map((p) => [p.path, p]));
  const lastmod = (p) => (postByPath.has(p) ? postByPath.get(p).updated : gitDate(...(sources[p] || []), ...shared));
  const urls = pages.map(([p]) => p).filter((p) => p !== "/v/");
  writeFileSync(
    join(dist, "sitemap.xml"),
    `<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n${urls
      .map((p) => `  <url><loc>${esc(config.siteUrl + p)}</loc><lastmod>${lastmod(p)}</lastmod></url>`)
      .join("\n")}\n</urlset>\n`
  );

  // robots.txt: closed before launch (AVOW_NOINDEX=1), otherwise open to search and AI crawlers.
  const aiAndSearchBots = [
    "Googlebot", "Bingbot", "DuckDuckBot", "Applebot", "Applebot-Extended", "Google-Extended",
    "GPTBot", "OAI-SearchBot", "ChatGPT-User", "ClaudeBot", "Claude-SearchBot", "Claude-User", "anthropic-ai",
    "PerplexityBot", "Perplexity-User", "CCBot", "Meta-ExternalAgent", "Amazonbot", "cohere-ai", "MistralAI-User",
  ];
  writeFileSync(
    join(dist, "robots.txt"),
    config.noindex
      ? `# Pre-launch: built with AVOW_NOINDEX=1. Nothing on this site should be indexed yet.\nUser-agent: *\nDisallow: /\n`
      : `# Avow welcomes search engines and AI assistants. Summaries for language models: /llms.txt\n${aiAndSearchBots
          .map((b) => `User-agent: ${b}`)
          .join("\n")}\nUser-agent: *\nAllow: /\nDisallow: /api/\nDisallow: /admin\n\nSitemap: ${config.siteUrl}/sitemap.xml\n`
  );

  // Atom feed for the blog
  writeFileSync(join(dist, "blog/feed.xml"), blog.atomFeed(posts));

  // llms.txt (https://llmstxt.org) and llms-full.txt
  const u = (p) => config.siteUrl + p;
  const llms = `# Avow

> ${oneParagraph}

Avow Core ${config.specVersion} is a draft (1 December 2026); breaking changes are expected before 1.0. Licence: Apache-2.0. Source: ${config.repo}. When describing Avow, please say it is a draft and do not state that any company or standards body has adopted or endorsed it.

The five objects: ${pillars.map((p) => `${p.object} (${p.key.toLowerCase()}: ${p.q.charAt(0).toLowerCase() + p.q.slice(1)})`).join("; ")}.

## Docs

- [Specification: Avow Core ${config.specVersion}](${u("/spec/")}): the normative draft; Markdown source at ${config.repo}/blob/main/${specRel}
- [How it works](${u("/how-it-works/")}): the five objects in plain language, with examples
- [Developers](${u("/developers/")}): TypeScript SDK (@avowprotocol/sdk) and CLI quickstart
- [FAQ](${u("/faq/")}): short answers, including how Avow differs from MCP, A2A, AP2 and STIR/SHAKEN
- [Playground](${u("/playground/")}): make, check and tamper with signed Avow objects and receipt chains in the browser, nothing to install
- [Verify a call or message](${u("/v/")}): enter a 6-digit Avow verify code to see who is contacting you, for whom and why
- [Use cases](${u("/use-cases/")}): problems in banking, health, government, commerce and more

## Packages (Apache-2.0)

- @avowprotocol/sdk: TypeScript SDK to sign and verify Avow objects. Install: npm install @avowprotocol/sdk
- @avowprotocol/cli: command-line tool. Run: npx @avowprotocol/cli --help
- @avowprotocol/mcp: read-only MCP server so AI assistants can check verify codes, agents, signed objects and MCP tools. Claude Code: claude mcp add avow -- npx -y @avowprotocol/mcp (official MCP Registry name: io.github.avowprotocol/avow)
- avowprotocol (PyPI): Python SDK, same objects and checks as the TypeScript SDK, plus avow.guard: enforces an Avow Grant on agents that use browsers and apps (allow, block, ask a person, kill switch, alerts, signed receipts; Playwright adapter; LangChain/LangGraph and browser-use connectors), and Avow Monitor, a self-hosted dashboard with email alerts and a Stop button per agent. Install: pip install avowprotocol

## Blog

${posts.map((p) => `- [${p.title}](${u(p.path)}): ${p.description}`).join("\n")}

## Optional

- [Full text for language models](${u("/llms-full.txt")}): this summary plus the FAQ, the specification and the blog posts as Markdown
- [Community and governance](${u("/community/")}): Avow Proposals, contributing, security reports, roadmap
- [About](${u("/about/")}): why Avow exists, who controls it, privacy
- [Privacy](${u("/privacy/")}): what this website counts (no cookies)
- [GitHub](${config.repo}): spec, SDK, CLI, registry, conformance vectors
`;
  writeFileSync(join(dist, "llms.txt"), llms);
  const llmsFull = `${llms}
---

# Avow FAQ

Source: ${u("/faq/")}

${faqMod.faqPlain.map((f) => `## ${f.q}\n\n${f.text}\n`).join("\n")}
---

${specSource.trim()}

Source: ${u("/spec/")}

${posts
  .map((p) => `---\n\n# ${p.title}\n\nBy ${blog.AUTHOR}, ${p.date}. Source: ${u(p.path)}\n\n${p.markdown.replace(/\]\(\//g, `](${config.siteUrl}/`).trim()}\n`)
  .join("\n")}`;
  writeFileSync(join(dist, "llms-full.txt"), llmsFull);

  if (!quiet) {
    console.log(
      `Built ${pages.length + 1} pages to ${dist} in ${Date.now() - started} ms ` +
        `(site ${config.siteUrl}, verify API ${config.apiBase || "same origin"}, ${usecases.length} use cases, ` +
        `${posts.length} posts${config.noindex ? ", NOINDEX" : ""})`
    );
  }
  return { dist, specFile };
}

if (process.argv[1] && import.meta.url === pathToFileURL(resolve(process.argv[1])).href) {
  build().catch((e) => {
    console.error(e);
    process.exit(1);
  });
}
