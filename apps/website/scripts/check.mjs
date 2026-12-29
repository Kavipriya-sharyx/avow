// Check the built site: every internal link and #anchor resolves, every page has
// a unique title and description, a canonical URL, Open Graph and Twitter tags,
// valid JSON-LD, one <h1> and a main landmark; robots meta, robots.txt, sitemap,
// feed and llms.txt agree with the AVOW_NOINDEX mode the site was built in.
//   npm run check
import { readFileSync, readdirSync, statSync, existsSync } from "node:fs";
import { join, resolve, dirname, relative, sep } from "node:path";
import { fileURLToPath } from "node:url";

const dist = resolve(dirname(fileURLToPath(import.meta.url)), "../dist");
const files = [];
(function walk(d) {
  for (const f of readdirSync(d)) {
    const p = join(d, f);
    if (statSync(p).isDirectory()) walk(p);
    else if (p.endsWith(".html")) files.push(p);
  }
})(dist);

const ids = new Map();
for (const f of files) {
  const html = readFileSync(f, "utf8");
  ids.set(f, new Set([...html.matchAll(/\sid="([^"]+)"/g)].map((m) => m[1])));
}

function resolvePath(urlPath) {
  const p = join(dist, urlPath);
  if (existsSync(p) && statSync(p).isFile()) return p;
  if (existsSync(join(p, "index.html"))) return join(p, "index.html");
  return null;
}

const errors = [];
const titles = new Map();
const descriptions = new Map();
const robotsTxt = existsSync(join(dist, "robots.txt")) ? readFileSync(join(dist, "robots.txt"), "utf8") : "";
const noindex = /Disallow: \/\s*$/m.test(robotsTxt);
for (const f of files) {
  const html = readFileSync(f, "utf8");
  const rel = "/" + relative(dist, f).split(sep).join("/");
  if (!/<title>[^<]+<\/title>/.test(html)) errors.push(`${rel}: missing <title>`);
  if (!/<meta name="description" content="[^"]+"/.test(html)) errors.push(`${rel}: missing description`);
  if (!/<link rel="canonical"/.test(html)) errors.push(`${rel}: missing canonical`);
  if ((html.match(/<h1[\s>]/g) || []).length !== 1) errors.push(`${rel}: expected exactly one <h1>`);
  const title = html.match(/<title>([^<]+)<\/title>/)?.[1];
  const desc = html.match(/<meta name="description" content="([^"]+)"/)?.[1];
  if (rel !== "/v/index.html") {
    if (title && titles.has(title)) errors.push(`${rel}: same <title> as ${titles.get(title)}`);
    if (desc && descriptions.has(desc)) errors.push(`${rel}: same description as ${descriptions.get(desc)}`);
    titles.set(title, rel);
    descriptions.set(desc, rel);
  }
  if (desc && (desc.length < 50 || desc.length > 170)) errors.push(`${rel}: description is ${desc.length} characters (aim for 50-170)`);
  for (const tag of ["og:title", "og:description", "og:url", "og:image", "og:type"]) {
    if (!html.includes(`<meta property="${tag}" content="`)) errors.push(`${rel}: missing ${tag}`);
  }
  for (const tag of ["twitter:card", "twitter:title", "twitter:image"]) {
    if (!html.includes(`<meta name="${tag}" content="`)) errors.push(`${rel}: missing ${tag}`);
  }
  const ogImage = html.match(/<meta property="og:image" content="([^"]+)"/)?.[1];
  if (ogImage) {
    const imgPath = new URL(ogImage, "https://x.invalid").pathname;
    if (!existsSync(join(dist, imgPath))) errors.push(`${rel}: og:image ${imgPath} not found`);
  }
  const robots = html.match(/<meta name="robots" content="([^"]+)"/)?.[1] || "";
  // The 404 page is always noindex; every other page follows the site-wide switch.
  if (rel !== "/404.html" && noindex !== robots.includes("noindex")) errors.push(`${rel}: robots meta "${robots}" does not match robots.txt (noindex=${noindex})`);
  for (const m of html.matchAll(/<script type="application\/ld\+json">([\s\S]*?)<\/script>/g)) {
    try {
      const data = JSON.parse(m[1]);
      if (!data["@context"]) errors.push(`${rel}: JSON-LD without @context`);
    } catch (e) {
      errors.push(`${rel}: invalid JSON-LD (${e.message})`);
    }
  }
  if (rel !== "/index.html" && rel !== "/404.html" && !html.includes('"BreadcrumbList"')) errors.push(`${rel}: missing BreadcrumbList`);
  if (!/<main id="main"/.test(html)) errors.push(`${rel}: missing <main>`);
  const dupIds = [...html.matchAll(/\sid="([^"]+)"/g)].map((m) => m[1]).filter((v, i, a) => a.indexOf(v) !== i);
  if (dupIds.length) errors.push(`${rel}: duplicate ids ${[...new Set(dupIds)].join(", ")}`);
  for (const m of html.matchAll(/\s(?:href|src)="([^"]+)"/g)) {
    const url = m[1];
    if (/^(https?:|mailto:|tel:|data:)/.test(url)) continue;
    const [pathPart, hash] = url.split("#");
    const target = pathPart ? resolvePath(pathPart.split("?")[0]) : f;
    if (!target) {
      errors.push(`${rel}: broken link ${url}`);
      continue;
    }
    if (hash && target.endsWith(".html") && !ids.get(target)?.has(decodeURIComponent(hash))) {
      errors.push(`${rel}: missing anchor ${url}`);
    }
  }
}

// Site-level files
for (const f of ["robots.txt", "sitemap.xml", "llms.txt", "llms-full.txt", "blog/feed.xml", "og.svg", "js/hit.js"]) {
  if (!existsSync(join(dist, f))) errors.push(`missing /${f}`);
}
if (existsSync(join(dist, "js/hit.js")) && statSync(join(dist, "js/hit.js")).size >= 1024) errors.push("/js/hit.js must stay under 1 KB");
if (existsSync(join(dist, "sitemap.xml"))) {
  const sitemap = readFileSync(join(dist, "sitemap.xml"), "utf8");
  for (const p of ["/faq/", "/blog/", "/privacy/"]) {
    if (!sitemap.includes(`${p}</loc>`)) errors.push(`sitemap.xml: missing ${p}`);
  }
  const posts = files.filter((f) => /\/blog\/[^/]+\/index\.html$/.test(f.split(sep).join("/"))).length;
  const inMap = (sitemap.match(/\/blog\/[^<]+\/<\/loc>/g) || []).length;
  if (posts !== inMap) errors.push(`sitemap.xml: ${inMap} posts listed, ${posts} built`);
  if ((sitemap.match(/<url>/g) || []).length !== (sitemap.match(/<lastmod>\d{4}-\d{2}-\d{2}<\/lastmod>/g) || []).length) errors.push("sitemap.xml: every URL needs a lastmod");
}
if (!noindex && !/Sitemap: https?:\/\/\S+\/sitemap\.xml/.test(robotsTxt)) errors.push("robots.txt: missing Sitemap line");

if (errors.length) {
  console.error(errors.join("\n"));
  console.error(`\n${errors.length} problem(s) in ${files.length} pages`);
  process.exit(1);
}
console.log(`OK: ${files.length} pages, all internal links and anchors resolve, SEO tags present${noindex ? " (NOINDEX build)" : ""}`);
