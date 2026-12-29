// Render a 1200x630 social card PNG for each blog post into public/og/blog/<slug>.png
// with headless Chrome. Optional: the outputs are committed, and build.mjs falls back
// to /og.png for posts without one.
//   node scripts/og/render-blog.mjs            (CHROME=/path/to/chrome to override)
import { readFileSync, readdirSync, writeFileSync, mkdirSync, mkdtempSync, rmSync } from "node:fs";
import { execFileSync } from "node:child_process";
import { join, resolve, dirname } from "node:path";
import { tmpdir } from "node:os";
import { fileURLToPath, pathToFileURL } from "node:url";

const root = resolve(dirname(fileURLToPath(import.meta.url)), "../..");
const chrome = process.env.CHROME || "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome";
const out = join(root, "public/og/blog");
mkdirSync(out, { recursive: true });
const tmp = mkdtempSync(join(tmpdir(), "avow-og-"));
const esc = (s) => s.replace(/&/g, "&amp;").replace(/</g, "&lt;");
const base = readFileSync(join(root, "scripts/og/og.html"), "utf8");
const style = base.match(/<style>([\s\S]*?)<\/style>/)[1];
const brand = base.match(/<div class="brand">[\s\S]*?<\/div>/)[0].replace(/open protocol · draft [\d.]+/, "blog");

for (const f of readdirSync(join(root, "src/blog")).filter((f) => f.endsWith(".md"))) {
  const slug = f.slice(0, -3);
  const src = readFileSync(join(root, "src/blog", f), "utf8");
  const title = src.match(/^title:\s*(.+)$/m)[1].replace(/^["']|["']$/g, "");
  const tags = src.match(/^tags:\s*(.+)$/m)[1].split(",").map((t) => t.trim()).slice(0, 4);
  const size = title.length > 80 ? 52 : title.length > 55 ? 58 : 64;
  const html = `<!doctype html><html><head><meta charset="utf-8"><style>${style} h1{font-size:${size}px}</style></head><body><div class="w">
${brand}<div class="u">avowprotocol.dev/blog</div>
<h1>${esc(title)}</h1>
<div class="p">${tags.map((t) => `<span>${esc(t)}</span>`).join("")}</div></div></body></html>`;
  const page = join(tmp, `${slug}.html`);
  writeFileSync(page, html);
  execFileSync(chrome, ["--headless=new", "--disable-gpu", "--hide-scrollbars", "--window-size=1200,630", `--screenshot=${join(out, slug + ".png")}`, pathToFileURL(page).href], { stdio: "ignore" });
  console.log(`og/blog/${slug}.png`);
}
rmSync(tmp, { recursive: true, force: true });
