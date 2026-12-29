// Render a 1200x630 social card for each main page into public/og/pages/<slug>.png with
// headless Chrome. Optional: the outputs are committed, and layout.mjs falls back to /og.png
// for any page without one. The slug is the page path without slashes ("/use-cases/" -> "use-cases").
//   node scripts/og/render-pages.mjs            (CHROME=/path/to/chrome to override)
import { readFileSync, writeFileSync, mkdirSync, mkdtempSync, rmSync } from "node:fs";
import { execFileSync } from "node:child_process";
import { join, resolve, dirname } from "node:path";
import { tmpdir } from "node:os";
import { fileURLToPath, pathToFileURL } from "node:url";

const PAGES = [
  ["how-it-works", "How Avow works: five signed objects any agent can show", ["Agent Card", "Intent", "Grant", "Envelope", "Receipt"]],
  ["use-cases", "Use cases: trust for AI agents in every industry", ["Banking", "Health", "Government", "Commerce", "Telecom"]],
  ["developers", "Add Avow to your agent: SDK, CLI and MCP server", ["npm", "TypeScript", "CLI", "MCP"]],
  ["spec", "The Avow Core specification (draft 0.2)", ["JWS", "Ed25519", "Apache-2.0"]],
  ["verify", "Got a call or message from an AI? Check its 6-digit code.", ["Who", "For whom", "Why", "Allowed to"]],
  ["community", "Community and governance: build Avow in the open", ["Proposals", "Contributing", "Security"]],
  ["about", "Why Avow exists, and who controls it", ["Open", "Neutral", "Apache-2.0"]],
  ["faq", "Questions about AI agent identity, verify codes and privacy", ["FAQ"]],
  ["privacy", "No cookies. No trackers. Anonymous page counts only.", ["Privacy"]],
  ["blog", "The Avow blog: AI agent trust and developer guides", ["Guides", "Concepts", "Releases"]],
];

const root = resolve(dirname(fileURLToPath(import.meta.url)), "../..");
const chrome = process.env.CHROME || "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome";
const out = join(root, "public/og/pages");
mkdirSync(out, { recursive: true });
const tmp = mkdtempSync(join(tmpdir(), "avow-og-pages-"));
const esc = (s) => s.replace(/&/g, "&amp;").replace(/</g, "&lt;");
const base = readFileSync(join(root, "scripts/og/og.html"), "utf8");
const style = base.match(/<style>([\s\S]*?)<\/style>/)[1];
const brand = base.match(/<div class="brand">[\s\S]*?<\/div>/)[0];

for (const [slug, title, tags] of PAGES) {
  const size = title.length > 60 ? 58 : 64;
  const html = `<!doctype html><html><head><meta charset="utf-8"><style>${style} h1{font-size:${size}px}</style></head><body><div class="w">
${brand}<div class="u">avowprotocol.dev/${slug}</div>
<h1>${esc(title)}</h1>
<div class="p">${tags.map((t) => `<span>${esc(t)}</span>`).join("")}</div></div></body></html>`;
  const file = join(tmp, `${slug}.html`);
  writeFileSync(file, html);
  execFileSync(chrome, ["--headless=new", "--disable-gpu", "--hide-scrollbars", "--window-size=1200,630", `--screenshot=${join(out, slug + ".png")}`, pathToFileURL(file).href], { stdio: "ignore" });
  console.log(`og/pages/${slug}.png`);
}
rmSync(tmp, { recursive: true, force: true });
