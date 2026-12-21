// A small Markdown renderer for the Avow spec (CommonMark subset):
// headings, paragraphs, fenced code, tables, lists (with nesting), blockquotes,
// horizontal rules, and inline code, links, bold and italic.
// It also links section references such as "§4" or "§9.5" to their headings.
// Kept dependency-free on purpose; if the spec starts using more syntax, extend it here.

export function escapeHtml(s) {
  return String(s)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

// Build-time syntax colouring for JSON / JS / Python / shell: strings, object keys and comments.
export function highlight(raw, lang = "") {
  const py = lang === "python" || lang === "py";
  const re = lang === "sh" || lang === "bash" || lang === "http" || lang === "text"
    ? /(#[^\n]*)/g
    : py
      ? /("(?:[^"\\\n]|\\.)*"|'(?:[^'\\\n]|\\.)*')(\s*:)?|(#[^\n]*)/g
      : /("(?:[^"\\\n]|\\.)*"|'(?:[^'\\\n]|\\.)*'|`(?:[^`\\]|\\.)*`)(\s*:)?|(\/\/[^\n]*)/g;
  let out = "";
  let last = 0;
  for (const m of raw.matchAll(re)) {
    out += escapeHtml(raw.slice(last, m.index));
    if (lang === "sh" || lang === "bash" || lang === "http" || lang === "text") {
      // only treat "#" as a comment at line start or after whitespace
      const prev = raw[m.index - 1];
      out += prev === undefined || prev === "\n" || prev === " " ? `<span class="tok-com">${escapeHtml(m[0])}</span>` : escapeHtml(m[0]);
    } else if (m[3]) out += `<span class="tok-com">${escapeHtml(m[3])}</span>`;
    else if (m[2]) out += `<span class="tok-key">${escapeHtml(m[1])}</span>${escapeHtml(m[2])}`;
    else out += `<span class="tok-str">${escapeHtml(m[1])}</span>`;
    last = m.index + m[0].length;
  }
  return out + escapeHtml(raw.slice(last));
}

export function slugify(text) {
  return String(text)
    .toLowerCase()
    .replace(/<[^>]+>/g, "")
    .replace(/[`*_]/g, "")
    .replace(/&[a-z]+;/g, "")
    .replace(/[^a-z0-9\s.-]/g, "")
    .trim()
    .replace(/\./g, "-")
    .replace(/\s+/g, "-")
    .replace(/-+/g, "-")
    .replace(/^-|-$/g, "");
}

function renderInline(text, ctx) {
  const codes = [];
  let s = text.replace(/`([^`]+)`/g, (_, c) => {
    codes.push(`<code>${escapeHtml(c)}</code>`);
    return `\u0000${codes.length - 1}\u0000`;
  });
  s = escapeHtml(s);
  // links [text](url)
  s = s.replace(/\[([^\]]+)\]\(([^)\s]+)\)/g, (_, t, u) => `<a href="${u}">${t}</a>`);
  // bold, then italic
  s = s.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
  s = s.replace(/(^|[^\w*])\*([^*\s][^*]*?)\*(?!\w)/g, "$1<em>$2</em>");
  // section references
  if (ctx && ctx.sections) {
    s = s.replace(/§(\d+(?:\.\d+)?)/g, (m, num) => {
      const id = ctx.sections.get(num);
      return id ? `<a class="secref" href="#${id}">${m}</a>` : m;
    });
  }
  s = s.replace(/\u0000(\d+)\u0000/g, (_, i) => codes[Number(i)]);
  return s;
}

function splitRow(line) {
  let l = line.trim();
  if (l.startsWith("|")) l = l.slice(1);
  if (l.endsWith("|")) l = l.slice(0, -1);
  // split on pipes not inside backticks
  const cells = [];
  let cur = "";
  let inCode = false;
  for (const ch of l) {
    if (ch === "`") inCode = !inCode;
    if (ch === "|" && !inCode) {
      cells.push(cur.trim());
      cur = "";
    } else cur += ch;
  }
  cells.push(cur.trim());
  return cells;
}

const LIST_RE = /^(\s*)([-*+]|\d+\.)\s+(.*)$/;

function renderList(lines, ctx) {
  // lines: raw lines that belong to a list block
  const first = lines[0].match(LIST_RE);
  const baseIndent = first[1].length;
  const ordered = /\d/.test(first[2]);
  const items = [];
  for (const line of lines) {
    const m = line.match(LIST_RE);
    if (m && m[1].length === baseIndent) items.push([m[3]]);
    else items[items.length - 1].push(line);
  }
  const start = ordered ? parseInt(first[2], 10) : 1;
  const tag = ordered ? "ol" : "ul";
  const startAttr = ordered && start !== 1 ? ` start="${start}"` : "";
  const html = items
    .map(([head, ...rest]) => {
      const nested = rest.filter((l) => LIST_RE.test(l));
      const cont = rest.filter((l) => !LIST_RE.test(l)).map((l) => l.trim());
      const text = [head, ...cont].join(" ");
      return `<li>${renderInline(text, ctx)}${nested.length ? renderList(nested, ctx) : ""}</li>`;
    })
    .join("\n");
  return `<${tag}${startAttr}>\n${html}\n</${tag}>`;
}

/**
 * Render Markdown to HTML.
 * Returns { html, headings: [{level, text, id}], title }.
 */
export function renderMarkdown(src, { idPrefix = "" } = {}) {
  const lines = src.replace(/\r\n/g, "\n").split("\n");

  // Pass 1: headings and section map
  const headings = [];
  const sections = new Map();
  const used = new Set();
  let inFence = false;
  for (const line of lines) {
    if (/^```/.test(line)) inFence = !inFence;
    if (inFence) continue;
    const m = line.match(/^(#{1,6})\s+(.*?)\s*#*$/);
    if (!m) continue;
    const text = m[2];
    let id = idPrefix + slugify(text);
    let n = 2;
    while (used.has(id)) id = `${idPrefix}${slugify(text)}-${n++}`;
    used.add(id);
    headings.push({ level: m[1].length, text, id });
    const num = text.match(/^(\d+(?:\.\d+)?)\.?\s/);
    if (num && !sections.has(num[1])) sections.set(num[1], id);
  }
  const ctx = { sections };

  // Pass 2: blocks
  const out = [];
  let hIndex = 0;
  let i = 0;
  while (i < lines.length) {
    const line = lines[i];

    if (/^\s*$/.test(line)) {
      i++;
      continue;
    }

    const fence = line.match(/^```\s*([\w+-]*)/);
    if (fence) {
      const lang = fence[1];
      const body = [];
      i++;
      while (i < lines.length && !/^```/.test(lines[i])) body.push(lines[i++]);
      i++; // closing fence
      const cls = lang ? ` class="language-${escapeHtml(lang)}"` : "";
      out.push(`<pre${lang ? ` data-lang="${escapeHtml(lang)}"` : ""}><code${cls}>${highlight(body.join("\n"), lang)}</code></pre>`);
      continue;
    }

    const h = line.match(/^(#{1,6})\s+(.*?)\s*#*$/);
    if (h) {
      const { level, text, id } = headings[hIndex++];
      const anchor = level > 1 ? `<a class="anchor" href="#${id}" aria-label="Link to this section">#</a>` : "";
      out.push(`<h${level} id="${id}">${renderInline(text, null)}${anchor}</h${level}>`);
      i++;
      continue;
    }

    if (/^(-{3,}|\*{3,}|_{3,})\s*$/.test(line)) {
      out.push("<hr>");
      i++;
      continue;
    }

    if (/^\s*\|/.test(line) && i + 1 < lines.length && /^\s*\|?\s*:?-{3,}/.test(lines[i + 1])) {
      const head = splitRow(line);
      const aligns = splitRow(lines[i + 1]).map((c) =>
        c.startsWith(":") && c.endsWith(":") ? "center" : c.endsWith(":") ? "right" : ""
      );
      i += 2;
      const rows = [];
      while (i < lines.length && /^\s*\|/.test(lines[i])) rows.push(splitRow(lines[i++]));
      const al = (k) => (aligns[k] ? ` style="text-align:${aligns[k]}"` : "");
      out.push(
        `<div class="table-wrap"><table>\n<thead><tr>${head.map((c, k) => `<th scope="col"${al(k)}>${renderInline(c, ctx)}</th>`).join("")}</tr></thead>\n<tbody>\n${rows
          .map((r) => `<tr>${r.map((c, k) => `<td${al(k)}>${renderInline(c, ctx)}</td>`).join("")}</tr>`)
          .join("\n")}\n</tbody></table></div>`
      );
      continue;
    }

    if (/^>\s?/.test(line)) {
      const body = [];
      while (i < lines.length && /^>\s?/.test(lines[i])) body.push(lines[i++].replace(/^>\s?/, ""));
      out.push(`<blockquote>${renderMarkdown(body.join("\n"), { idPrefix: idPrefix + "q-" }).html}</blockquote>`);
      continue;
    }

    if (LIST_RE.test(line) && !/^\s{4,}/.test(line)) {
      const block = [line];
      i++;
      while (i < lines.length) {
        const l = lines[i];
        if (/^\s*$/.test(l)) {
          // a blank line ends the list unless the next line continues it
          if (i + 1 < lines.length && (LIST_RE.test(lines[i + 1]) || /^\s{2,}\S/.test(lines[i + 1]))) {
            i++;
            continue;
          }
          break;
        }
        if (LIST_RE.test(l) || /^\s{2,}\S/.test(l)) {
          block.push(l);
          i++;
        } else break;
      }
      out.push(renderList(block, ctx));
      continue;
    }

    // paragraph
    const para = [];
    while (
      i < lines.length &&
      !/^\s*$/.test(lines[i]) &&
      !/^(#{1,6})\s/.test(lines[i]) &&
      !/^```/.test(lines[i]) &&
      !/^\s*\|/.test(lines[i]) &&
      !/^>\s?/.test(lines[i]) &&
      !LIST_RE.test(lines[i])
    ) {
      para.push(lines[i++]);
    }
    if (para.length === 0) {
      // safety: unknown construct, emit as text
      para.push(lines[i++]);
    }
    // Lines that each start with a bold label ("**Status:** …") are kept on separate lines.
    const labelled = para.length > 1 && para.every((l) => /^\*\*[^*]+:\*\*/.test(l.trim()));
    const joined = para
      .map((l, k) => {
        const hard = /\s{2,}$/.test(l) || (labelled && k < para.length - 1);
        return renderInline(l.trim(), ctx) + (hard ? "<br>" : "");
      })
      .join("\n");
    out.push(`<p>${joined}</p>`);
  }

  const title = headings.find((x) => x.level === 1)?.text ?? "";
  return { html: out.join("\n"), headings, title };
}
