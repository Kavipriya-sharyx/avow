// Avow playground: make, check and tamper with Avow objects in the browser.
// Everything runs on this page with the browser's own crypto (WebCrypto Ed25519).
// The only network call is the optional fetch of https://<domain>/.well-known/avow/jwks.json.
//
// The core functions are also exported as globalThis.AvowPlayground so they can be tested in Node.
(function (root) {
  "use strict";

  var subtle = root.crypto && root.crypto.subtle;
  var enc = new TextEncoder();
  var dec = new TextDecoder();

  var TYP = {
    card: "avow-card+jwt",
    intent: "avow-intent+jwt",
    grant: "avow-grant+jwt",
    envelope: "avow-env+jwt",
    receipt: "avow-receipt+jwt",
  };
  var KINDS = {
    "avow-card+jwt": { name: "Agent Card", what: "who the agent is, who runs it and what it may ever do" },
    "avow-intent+jwt": { name: "Intent", what: "why the agent is contacting someone, and for whom" },
    "avow-grant+jwt": { name: "Grant", what: "what the agent is allowed to do, and until when" },
    "avow-env+jwt": { name: "Envelope", what: "one signed message or action, tied to its exact content" },
    "avow-receipt+jwt": { name: "Receipt", what: "a signed record of what happened" },
  };
  var VERSIONS = ["avow/0.1", "avow/0.2"];
  var MAX_IAT_SKEW = 300;
  var ID_RE = /^avow:([a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)*):(agent|machine|org|human):([a-z0-9][a-z0-9._-]{0,62})$/;

  // ---------------------------------------------------------------- encoding

  function b64u(bytes) {
    var s = "";
    for (var i = 0; i < bytes.length; i++) s += String.fromCharCode(bytes[i]);
    return btoa(s).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
  }
  function unb64u(str) {
    if (!/^[A-Za-z0-9_-]*$/.test(str)) throw new Error("not base64url");
    var s = str.replace(/-/g, "+").replace(/_/g, "/");
    while (s.length % 4) s += "=";
    var bin = atob(s);
    var out = new Uint8Array(bin.length);
    for (var i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
    return out;
  }
  function jsonPart(obj) { return b64u(enc.encode(JSON.stringify(obj))); }

  function parseAvowId(id) {
    if (typeof id !== "string" || id.length > 400) return null;
    var m = ID_RE.exec(id);
    return m && m[1].length <= 253 ? { domain: m[1], kind: m[2], name: m[3] } : null;
  }

  /** Avow hash (§3.3): sha256:<base64url> of the UTF-8 bytes. */
  async function avowHash(str) {
    var d = await subtle.digest("SHA-256", enc.encode(str));
    return "sha256:" + b64u(new Uint8Array(d));
  }

  /** RFC 7638 thumbprint of an Ed25519 key: the Avow kid (§3.2). */
  async function thumbprint(jwk) {
    var d = await subtle.digest("SHA-256", enc.encode(JSON.stringify({ crv: jwk.crv, kty: jwk.kty, x: jwk.x })));
    return b64u(new Uint8Array(d));
  }

  function isEd25519(k) { return !!k && k.kty === "OKP" && k.crv === "Ed25519" && typeof k.x === "string"; }

  /** Splits a compact JWS. Throws an Error with a plain-English message when it can't. */
  function decodeJws(jws) {
    var t = String(jws || "").replace(/\s+/g, "");
    var parts = t.split(".");
    if (parts.length !== 3 || !parts[0] || !parts[1] || !parts[2]) {
      throw new Error("A token has three parts separated by dots. This text has " + parts.length + " part" + (parts.length === 1 ? "" : "s") + ".");
    }
    var header, payload;
    try { header = JSON.parse(dec.decode(unb64u(parts[0]))); } catch (e) { throw new Error("The first part (the header) is not readable JSON."); }
    try { payload = JSON.parse(dec.decode(unb64u(parts[1]))); } catch (e) { throw new Error("The middle part (the content) is not readable JSON. The token may be cut off or changed."); }
    if (!header || typeof header !== "object" || !payload || typeof payload !== "object") throw new Error("The header and content must be JSON objects.");
    var sig;
    try { sig = unb64u(parts[2]); } catch (e) { throw new Error("The last part (the signature) is not valid base64url."); }
    return { jws: t, header: header, payload: payload, signingInput: parts[0] + "." + parts[1], sig: sig };
  }

  // ---------------------------------------------------------------- keys and signatures

  async function generateKey() {
    if (!subtle) throw new Error("no_webcrypto");
    var pair;
    try {
      pair = await subtle.generateKey({ name: "Ed25519" }, true, ["sign", "verify"]);
    } catch (e) {
      throw new Error("no_ed25519");
    }
    var jwk = await subtle.exportKey("jwk", pair.publicKey);
    var kid = await thumbprint(jwk);
    return { privateKey: pair.privateKey, kid: kid, publicJwk: { kty: "OKP", crv: "Ed25519", x: jwk.x, kid: kid, alg: "EdDSA", use: "sig" } };
  }

  /** Signs like the SDK's signObject: header {alg, typ, kid, iss}, payload = JSON.stringify(payload). */
  async function signJws(typ, payload, key, iss) {
    var input = jsonPart({ alg: "EdDSA", typ: typ, kid: key.kid, iss: iss }) + "." + jsonPart(payload);
    var sig = await subtle.sign({ name: "Ed25519" }, key.privateKey, enc.encode(input));
    return input + "." + b64u(new Uint8Array(sig));
  }

  async function verifySignature(decoded, jwk) {
    var key;
    try {
      key = await subtle.importKey("jwk", { kty: "OKP", crv: "Ed25519", x: jwk.x }, { name: "Ed25519" }, false, ["verify"]);
    } catch (e) {
      var err = new Error("This browser cannot check Ed25519 signatures, or the key is broken.");
      err.code = "no_ed25519";
      throw err;
    }
    return subtle.verify({ name: "Ed25519" }, key, decoded.sig, enc.encode(decoded.signingInput));
  }

  /** Finds a key by kid in a JWK set; keys without a kid match on their thumbprint (like the SDK). */
  async function findKey(set, kid) {
    if (!set || !Array.isArray(set.keys)) return null;
    for (var i = 0; i < set.keys.length; i++) {
      var k = set.keys[i];
      if (!isEd25519(k)) continue;
      var id = typeof k.kid === "string" ? k.kid : await thumbprint(k);
      if (id === kid) return k;
    }
    return null;
  }

  /** Reads pasted key text: a JWK set, one JWK, or an array of JWKs. Returns {keys: [...]}. */
  function parseKeyText(text) {
    var v;
    try { v = JSON.parse(text); } catch (e) { throw new Error("The keys are not valid JSON. Paste the whole jwks.json, for example {\"keys\": [ ... ]}."); }
    if (Array.isArray(v)) return { keys: v };
    if (v && Array.isArray(v.keys)) return v;
    if (isEd25519(v)) return { keys: [v] };
    throw new Error("Paste a key set like {\"keys\": [ ... ]} or one key like {\"kty\": \"OKP\", \"crv\": \"Ed25519\", \"x\": ...}.");
  }

  /** Fetches https://<domain>/.well-known/avow/jwks.json for an Avow ID. */
  async function fetchDomainKeys(iss, fetchFn) {
    var id = parseAvowId(iss);
    if (!id) {
      var bad = new Error("The signer \"" + iss + "\" is not a valid Avow ID, so this page can't tell which website holds its keys.");
      bad.code = "bad_id";
      throw bad;
    }
    var url = "https://" + id.domain + "/.well-known/avow/jwks.json";
    var res;
    try {
      res = await (fetchFn || root.fetch)(url, { mode: "cors", credentials: "omit", headers: { accept: "application/json" } });
    } catch (e) {
      var err = new Error("Your browser could not read " + url + ". Usually this means the website does not allow other sites to read the file (no CORS header), or it is offline. Open the link yourself, copy the text and use \"Paste keys\".");
      err.code = "key_fetch_failed";
      err.url = url;
      throw err;
    }
    if (!res.ok) {
      var e2 = new Error(url + " answered with HTTP " + res.status + ". The website does not publish Avow keys at that address.");
      e2.code = "key_fetch_failed";
      e2.url = url;
      throw e2;
    }
    var set;
    try { set = await res.json(); } catch (e) { set = null; }
    if (!set || !Array.isArray(set.keys)) {
      var e3 = new Error(url + " is not a key set ({\"keys\": [ ... ]}).");
      e3.code = "key_fetch_failed";
      e3.url = url;
      throw e3;
    }
    return { set: set, url: url };
  }

  // ---------------------------------------------------------------- checking one token

  /**
   * Checks a token in the order of the spec (§3.3): header, key, signature, then the claims.
   * getKeys(iss) returns {set, source} or throws. Returns {ok, code, steps: [{ok, title, text}], decoded, hash}.
   * ok is true / false / null (null: decoded but the signature could not be checked).
   */
  async function checkToken(jws, getKeys, now) {
    now = now == null ? Math.floor(Date.now() / 1000) : now;
    var steps = [];
    function step(ok, title, text) { steps.push({ ok: ok, title: title, text: text }); }
    var d;
    try {
      d = decodeJws(jws);
    } catch (e) {
      step(false, "Readable token", e.message);
      return { ok: false, code: "malformed", steps: steps };
    }
    var h = d.header, p = d.payload;
    var result = { decoded: d, steps: steps, hash: await avowHash(d.jws) };
    var kind = KINDS[h.typ];
    step(true, "Readable token", "The header and content are readable." + (kind ? " It is an Avow " + kind.name + ": " + kind.what + "." : ""));

    function fail(code) { result.ok = false; result.code = code; return result; }
    if (h.alg !== "EdDSA") { step(false, "Signature type", "Avow uses EdDSA (Ed25519) signatures. This token says " + JSON.stringify(h.alg) + "."); return fail("bad_alg"); }
    if (!kind) { step(false, "Object type", "The header type " + JSON.stringify(h.typ) + " is not an Avow object type."); return fail("bad_typ"); }
    if (typeof h.kid !== "string" || !h.kid) { step(false, "Key name", "The header has no \"kid\", so no one can tell which key signed it."); return fail("missing_kid"); }
    if (typeof h.iss !== "string" || !h.iss) { step(false, "Signer", "The header does not say who signed it (\"iss\")."); return fail("iss_mismatch"); }
    step(true, "Header", "Signed with Ed25519 by " + h.iss + " using key " + h.kid + ".");

    var keys;
    try {
      keys = await getKeys(h.iss, d);
    } catch (e) {
      step(null, "Public key", e.message);
      result.ok = null;
      result.code = e.code || "key_fetch_failed";
      return result;
    }
    var jwk = await findKey(keys.set, h.kid);
    if (!jwk) {
      step(false, "Public key", "Key " + h.kid + " is not in " + keys.source + ". The token was signed with a key the signer does not publish there." +
        (parseAvowId(h.iss) && parseAvowId(h.iss).kind !== "org" ? " Agents often sign with their own key, listed in their Agent Card (\"keys\"). Paste those keys to check it." : ""));
      return fail("unknown_key");
    }
    step(true, "Public key", "Found key " + h.kid + " in " + keys.source + ".");

    var good;
    try {
      good = await verifySignature(d, jwk);
    } catch (e) {
      step(null, "Signature", e.message);
      result.ok = null;
      result.code = e.code || "no_ed25519";
      return result;
    }
    if (!good) {
      step(false, "Signature", "The signature does NOT match. The token was changed after it was signed, or a different key signed it. Do not trust anything in it.");
      return fail("bad_signature");
    }
    step(true, "Signature", "The signature matches. Nobody changed the token after " + h.iss + " signed it.");

    if (p.iss !== h.iss) { step(false, "Signer matches", "The header says " + h.iss + " but the content says " + JSON.stringify(p.iss) + "."); return fail("iss_mismatch"); }
    if (VERSIONS.indexOf(p.v) < 0) { step(false, "Version", "\"v\" must be one of " + VERSIONS.join(", ") + " (it is " + JSON.stringify(p.v) + ")."); return fail("bad_version"); }
    if (typeof p.iat === "number" && p.iat > now + MAX_IAT_SKEW) {
      step(false, "Time", "It says it was signed " + ago(p.iat - now) + " in the future. Clocks may differ by at most 5 minutes.");
      return fail("iat_in_future");
    }
    if (typeof p.exp === "number" && now >= p.exp) {
      step(false, "Time", "It expired " + ago(now - p.exp) + " ago (" + when(p.exp) + "). An expired " + kind.name + " must not be accepted.");
      return fail("expired");
    }
    var t = typeof p.iat === "number" ? "Signed " + when(p.iat) + "." : "No signing time.";
    if (typeof p.exp === "number") t += " Valid until " + when(p.exp) + " (" + ago(p.exp - now) + " left).";
    else t += " It does not expire.";
    if (p.nbf !== undefined) t += " It has an \"nbf\" field, which Avow does not use.";
    step(true, "Time", t);

    if (h.typ === TYP.receipt) {
      step(true, "Receipt", "Log " + p.log + ", number " + p.seq + ": " + p.action + " → " + p.outcome + "." +
        (p.prev ? " It points to the previous receipt " + short(p.prev) + "." : " It is the first receipt in its log."));
    }
    result.ok = true;
    return result;
  }

  // ---------------------------------------------------------------- receipt chain

  /** Same rules as the SDK's verifyReceiptChain (§8). Returns {ok, code, brokenAt, reason, rows, head}. */
  async function checkChain(list, getKeys, now) {
    var tokens = list.map(function (s) { return String(s).trim(); }).filter(Boolean);
    if (!tokens.length) return { ok: false, code: "chain_empty", reason: "No receipts were given.", rows: [] };
    var rows = [];
    var previous = null, previousHash = "";
    for (var i = 0; i < tokens.length; i++) {
      var r = await checkToken(tokens[i], getKeys, now);
      var p = r.decoded ? r.decoded.payload : {};
      var row = { index: i, seq: p.seq, action: p.action, outcome: p.outcome, hash: r.hash, ok: r.ok };
      rows.push(row);
      if (r.ok !== true) {
        var last = r.steps[r.steps.length - 1];
        return { ok: r.ok === null ? null : false, brokenAt: i, code: r.code, reason: "Receipt " + (i + 1) + ": " + (last ? last.text : "could not be checked."), rows: rows };
      }
      if (r.decoded.header.typ !== TYP.receipt) {
        row.ok = false;
        return { ok: false, brokenAt: i, code: "bad_typ", reason: "Item " + (i + 1) + " is a " + KINDS[r.decoded.header.typ].name + ", not a Receipt.", rows: rows };
      }
      if (previous) {
        if (p.log !== previous.log) {
          row.ok = false;
          return { ok: false, brokenAt: i, code: "log_mismatch", reason: "Receipt " + (i + 1) + " is from log " + p.log + ", not " + previous.log + ". A chain is one log.", rows: rows };
        }
        if (p.seq !== previous.seq + 1) {
          row.ok = false;
          return { ok: false, brokenAt: i, code: "seq_gap", reason: "Receipt " + (i + 1) + " has number " + p.seq + " but " + (previous.seq + 1) + " was expected: a receipt is missing or out of order.", rows: rows };
        }
        if (p.prev !== previousHash) {
          row.ok = false;
          return { ok: false, brokenAt: i, code: "prev_mismatch", reason: "Receipt " + (i + 1) + " does not point to the hash of receipt " + i + ": the earlier receipt was changed or replaced.", rows: rows };
        }
      }
      previous = p;
      previousHash = r.hash;
    }
    return { ok: true, rows: rows, head: previousHash };
  }

  // ---------------------------------------------------------------- the sample

  function uuid() {
    if (root.crypto.randomUUID) return root.crypto.randomUUID();
    var b = root.crypto.getRandomValues(new Uint8Array(16));
    b[6] = (b[6] & 15) | 64; b[8] = (b[8] & 63) | 128;
    var h = Array.prototype.map.call(b, function (x) { return (x + 256).toString(16).slice(1); }).join("");
    return h.slice(0, 8) + "-" + h.slice(8, 12) + "-" + h.slice(12, 16) + "-" + h.slice(16, 20) + "-" + h.slice(20);
  }

  /**
   * A small clinic: the org key signs the Agent Card and the Grant; the agent key (listed in the
   * card) signs the Intent and three chained receipts. Payload fields follow the SDK's create* helpers.
   */
  async function makeSample(now) {
    now = now == null ? Math.floor(Date.now() / 1000) : now;
    var org = await generateKey();
    var agent = await generateKey();
    var ORG = "avow:clinic.example:org:clinic";
    var AGENT = "avow:clinic.example:agent:booking";
    var V = "avow/0.2";

    var card = await signJws(TYP.card, {
      v: V, iss: ORG, iat: now, jti: uuid(),
      sub: AGENT, kind: "agent", name: "Clinic booking assistant",
      operator: { id: ORG, name: "Example Clinic" }, ai: true,
      purposes: ["appointment", "booking"], max_scopes: ["booking.request", "message.send"],
      keys: { keys: [agent.publicJwk] },
      opt_out: { say: "STOP" },
    }, org, ORG);

    var grant = await signJws(TYP.grant, {
      v: V, iss: ORG, iat: now, jti: uuid(), exp: now + 30 * 86400,
      sub: AGENT, scopes: ["booking.request", "message.send"],
      limits: { hours: { tz: "Asia/Kolkata", from: "09:00", to: "19:00" } },
    }, org, ORG);
    var grantHash = await avowHash(grant);

    var intent = await signJws(TYP.intent, {
      v: V, iss: AGENT, iat: now, jti: uuid(), exp: now + 3600,
      to: { type: "avow", value: "avow:hospital.example:agent:desk" },
      purpose: "booking", purpose_text: "Book a follow-up visit for a patient",
      on_behalf_of: ORG, grant: grantHash,
    }, agent, AGENT);
    var intentHash = await avowHash(intent);

    var steps = [
      { action: "booking.request", outcome: "done", detail: { note: "slot held for 10:30" } },
      { action: "message.send", outcome: "done", detail: { note: "confirmation sent" } },
      { action: "payment.initiate", outcome: "denied", detail: { code: "scope_denied", reason: "the grant does not allow payments" } },
    ];
    var receipts = [];
    for (var i = 0; i < steps.length; i++) {
      var p = { v: V, iss: AGENT, iat: now + i, jti: uuid(), action: steps[i].action, outcome: steps[i].outcome,
        intent: intentHash, grant: grantHash, detail: steps[i].detail, log: AGENT, seq: i + 1 };
      if (i > 0) p.prev = await avowHash(receipts[i - 1]);
      receipts.push(await signJws(TYP.receipt, p, agent, AGENT));
    }
    return {
      org: ORG, agent: AGENT,
      jwks: { keys: [org.publicJwk, agent.publicJwk] },
      tokens: { card: card, grant: grant, intent: intent, receipts: receipts },
    };
  }

  /**
   * Changes the content of a token but keeps its old signature, the way an attacker would.
   * A receipt's outcome or a grant's scopes are changed; otherwise one character of the text.
   */
  function tamper(jws) {
    var d = decodeJws(jws);
    var p = JSON.parse(JSON.stringify(d.payload));
    var what;
    if (d.header.typ === TYP.receipt && p.outcome === "denied") { p.outcome = "done"; what = "changed the outcome from \"denied\" to \"done\""; }
    else if (d.header.typ === TYP.receipt) { p.outcome = "failed"; what = "changed the outcome to \"failed\""; }
    else if (Array.isArray(p.scopes)) { p.scopes = p.scopes.concat("payment.initiate"); what = "added \"payment.initiate\" to the allowed actions"; }
    else if (typeof p.name === "string") { p.name = p.name.replace(/.$/, function (c) { return c === "t" ? "T" : "t"; }); what = "changed one letter of the name"; }
    else { p.jti = String(p.jti).replace(/.$/, function (c) { return c === "0" ? "1" : "0"; }); what = "changed one character of the id"; }
    var parts = d.jws.split(".");
    return { jws: parts[0] + "." + jsonPart(p) + "." + parts[2], what: what };
  }

  // ---------------------------------------------------------------- helpers for text

  function ago(s) {
    s = Math.abs(Math.round(s));
    if (s < 90) return s + " second" + (s === 1 ? "" : "s");
    if (s < 5400) return Math.round(s / 60) + " minutes";
    if (s < 172800) return Math.round(s / 3600) + " hours";
    return Math.round(s / 86400) + " days";
  }
  function when(t) {
    try { return new Date(t * 1000).toISOString().replace("T", " ").replace(/\.\d+Z$/, " UTC"); } catch (e) { return String(t); }
  }
  function short(h) { return String(h).length > 20 ? String(h).slice(0, 16) + "…" : String(h); }

  var core = {
    TYP: TYP, KINDS: KINDS, b64u: b64u, unb64u: unb64u, parseAvowId: parseAvowId, avowHash: avowHash,
    thumbprint: thumbprint, decodeJws: decodeJws, generateKey: generateKey, signJws: signJws,
    verifySignature: verifySignature, findKey: findKey, parseKeyText: parseKeyText,
    fetchDomainKeys: fetchDomainKeys, checkToken: checkToken, checkChain: checkChain,
    makeSample: makeSample, tamper: tamper,
  };
  root.AvowPlayground = core;

  if (typeof document === "undefined") return;

  // ================================================================ page wiring

  var $ = function (id) { return document.getElementById(id); };
  var sample = null;

  function el(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text != null) n.textContent = text;
    return n;
  }
  function pre(obj) { var p = el("pre", "pg-json"); p.textContent = JSON.stringify(obj, null, 2); return p; }
  function clear(n) { while (n.firstChild) n.removeChild(n.firstChild); }
  function mark(ok) { return ok === true ? "✓" : ok === false ? "✗" : "?"; }
  function cls(ok) { return ok === true ? "pg-ok" : ok === false ? "pg-bad" : "pg-warn"; }

  function cryptoMessage(e) {
    if (e && (e.message === "no_ed25519" || e.code === "no_ed25519")) {
      return "This browser does not support Ed25519 signatures yet. Please use a recent Chrome, Edge (113+), Firefox (129+) or Safari (17+).";
    }
    if (e && e.message === "no_webcrypto") return "This page needs the browser's built-in crypto, which is only available on https pages.";
    return (e && e.message) || "Something went wrong.";
  }

  // Where keys come from: "sample", "fetch" or "paste".
  function keySource() {
    var r = document.querySelector('input[name="pg-keys"]:checked');
    return r ? r.value : "fetch";
  }
  function getKeysFn() {
    var src = keySource();
    if (src === "sample") {
      return async function () {
        if (!sample) throw new Error("There is no sample yet. Press \"Make a sample\" first, or choose another place to get the keys.");
        return { set: sample.jwks, source: "the sample keys made in this browser" };
      };
    }
    if (src === "paste") {
      var text = $("pg-jwks").value.trim();
      return async function () {
        if (!text) throw new Error("The \"Paste keys\" box is empty. Paste the signer's jwks.json there.");
        return { set: parseKeyText(text), source: "the keys you pasted" };
      };
    }
    var cache = {};
    return async function (iss) {
      if (!cache[iss]) cache[iss] = fetchDomainKeys(iss);
      var got = await cache[iss];
      return { set: got.set, source: got.url };
    };
  }

  function renderToken(out, r) {
    clear(out);
    var verdict = el("div", "pg-verdict " + cls(r.ok));
    var head = el("p", "pg-verdict-head");
    head.textContent = r.ok === true ? "✓ Valid: the signature and the basic rules check out." :
      r.ok === false ? "✗ Not valid (" + r.code + ")." : "? Read, but the signature could not be checked.";
    verdict.appendChild(head);
    var ol = el("ol", "pg-steps");
    r.steps.forEach(function (s) {
      var li = el("li", cls(s.ok));
      li.appendChild(el("strong", null, mark(s.ok) + " " + s.title + ": "));
      li.appendChild(document.createTextNode(s.text));
      ol.appendChild(li);
    });
    verdict.appendChild(ol);
    out.appendChild(verdict);
    if (r.decoded) {
      var grid = el("div", "pg-decoded");
      var a = el("div"); a.appendChild(el("h3", null, "Header")); a.appendChild(pre(r.decoded.header));
      var b = el("div"); b.appendChild(el("h3", null, "Content")); b.appendChild(pre(r.decoded.payload));
      grid.appendChild(a); grid.appendChild(b);
      out.appendChild(grid);
      var hp = el("p", "small muted");
      hp.appendChild(document.createTextNode("Avow hash of this token (used by \"prev\" and other references): "));
      hp.appendChild(el("code", null, r.hash));
      out.appendChild(hp);
    }
    if (r.ok === true) out.appendChild(el("p", "small muted", "This page checks the signature, the signer, the version and the times. Your app should use the Avow SDK, which also checks every field, the grant and revocations."));
    out.focus();
  }

  async function runToken() {
    var out = $("pg-result");
    var text = $("pg-token").value.trim();
    if (!text) { clear(out); out.appendChild(el("p", "pg-warn", "Paste a token first, or make a sample.")); return; }
    clear(out); out.appendChild(el("p", "muted", "Checking…"));
    try {
      renderToken(out, await checkToken(text, getKeysFn()));
    } catch (e) {
      clear(out); out.appendChild(el("p", "pg-bad", cryptoMessage(e)));
    }
  }

  async function runChain() {
    var out = $("pg-chain-result");
    var lines = $("pg-chain").value.split(/\s*\n\s*/).filter(Boolean);
    clear(out); out.appendChild(el("p", "muted", "Checking…"));
    var r;
    try { r = await checkChain(lines, getKeysFn()); } catch (e) { clear(out); out.appendChild(el("p", "pg-bad", cryptoMessage(e))); return; }
    clear(out);
    var v = el("div", "pg-verdict " + cls(r.ok));
    v.appendChild(el("p", "pg-verdict-head", r.ok ? "✓ The chain is complete: " + r.rows.length + " receipt" + (r.rows.length === 1 ? "" : "s") + ", none missing, none changed." :
      (r.ok === null ? "? " : "✗ Broken (" + r.code + "): ") + r.reason));
    if (r.rows.length) {
      var wrap = el("div", "table-wrap");
      var t = el("table", "pg-table");
      var tr = el("tr");
      ["#", "Number", "Action", "Outcome", "Check"].forEach(function (h) { tr.appendChild(el("th", null, h)); });
      var thead = el("thead"); thead.appendChild(tr); t.appendChild(thead);
      var tb = el("tbody");
      r.rows.forEach(function (row) {
        var x = el("tr");
        [String(row.index + 1), row.seq == null ? "" : String(row.seq), row.action || "", row.outcome || "", mark(row.ok)].forEach(function (c, j) {
          var td = el("td", j === 4 ? cls(row.ok) : null, c); x.appendChild(td);
        });
        tb.appendChild(x);
      });
      t.appendChild(tb); wrap.appendChild(t); v.appendChild(wrap);
    }
    if (r.ok) {
      var p = el("p", "small");
      p.appendChild(document.createTextNode("Log head (hash of the last receipt): "));
      p.appendChild(el("code", null, r.head));
      p.appendChild(document.createTextNode(". If the operator publishes this head, anyone can later prove no receipt before it was removed or changed."));
      v.appendChild(p);
    }
    out.appendChild(v);
    out.focus();
  }

  function syncPaste() { $("pg-jwks-wrap").hidden = keySource() !== "paste"; }
  function useSampleKeys() { $("pg-keys-sample").checked = true; syncPaste(); }

  function useToken(jws, note) {
    $("pg-token").value = jws;
    var n = $("pg-token-note");
    n.textContent = note || "";
    n.hidden = !note;
    runToken();
    $("pg-check").scrollIntoView({ behavior: "smooth", block: "start" });
  }

  function renderSample() {
    var box = $("pg-sample");
    clear(box);
    var items = [
      ["Agent Card", sample.tokens.card, "signed by the clinic (" + sample.org + ")"],
      ["Grant", sample.tokens.grant, "signed by the clinic: may request bookings and send messages"],
      ["Intent", sample.tokens.intent, "signed by the agent: why it contacts the hospital"],
    ].concat(sample.tokens.receipts.map(function (r, i) {
      var p = decodeJws(r).payload;
      return ["Receipt " + (i + 1), r, p.action + " → " + p.outcome];
    }));
    var ul = el("ul", "pg-sample-list");
    items.forEach(function (it) {
      var li = el("li");
      li.appendChild(el("strong", null, it[0]));
      li.appendChild(document.createTextNode(" · " + it[2] + " "));
      var b = el("button", "btn pg-small", "Check this");
      b.type = "button";
      b.addEventListener("click", function () { useSampleKeys(); useToken(it[1]); });
      li.appendChild(b);
      var code = el("code", "pg-tok", it[1]);
      li.appendChild(code);
      ul.appendChild(li);
    });
    box.appendChild(ul);
    var det = el("details");
    det.appendChild(el("summary", null, "Sample public keys (jwks.json)"));
    det.appendChild(pre(sample.jwks));
    box.appendChild(det);
    $("pg-tamper").hidden = false;
    $("pg-sample-chain").disabled = false;
    $("pg-sample-chain-broken").disabled = false;
  }

  async function onMakeSample() {
    var status = $("pg-sample-status");
    status.textContent = "Making keys and signing…";
    try {
      sample = await makeSample();
      status.textContent = "Done. Two new keys were made in this browser (they never leave it), and 6 objects were signed.";
      useSampleKeys();
      renderSample();
    } catch (e) {
      status.textContent = cryptoMessage(e);
    }
  }

  function onTamper() {
    if (!sample) return;
    var last = sample.tokens.receipts[sample.tokens.receipts.length - 1];
    var t = tamper(last);
    useSampleKeys();
    useToken(t.jws, "Tampered: we " + t.what + " in Receipt 3 but kept the old signature, like an attacker would. Watch the signature check fail.");
  }

  function onSampleChain(broken) {
    if (!sample) return;
    var r = sample.tokens.receipts.slice();
    if (broken) r.splice(1, 1); // remove the middle receipt
    $("pg-chain").value = r.join("\n");
    $("pg-chain-note").textContent = broken ? "Receipt 2 was removed from the list. Watch the chain check find the gap." : "";
    $("pg-chain-note").hidden = !broken;
    useSampleKeys();
    runChain();
  }

  function init() {
    if (!$("pg-make")) return;
    $("pg-make").addEventListener("click", onMakeSample);
    $("pg-tamper").addEventListener("click", onTamper);
    $("pg-run").addEventListener("click", runToken);
    $("pg-chain-run").addEventListener("click", runChain);
    $("pg-sample-chain").addEventListener("click", function () { onSampleChain(false); });
    $("pg-sample-chain-broken").addEventListener("click", function () { onSampleChain(true); });
    $("pg-token").addEventListener("input", function () { $("pg-token-note").hidden = true; });
    var radios = document.querySelectorAll('input[name="pg-keys"]');
    Array.prototype.forEach.call(radios, function (r) { r.addEventListener("change", syncPaste); });
    syncPaste();
    if (!subtle) $("pg-sample-status").textContent = cryptoMessage(new Error("no_webcrypto"));
    // Deep link: /playground/#token=<jws>
    if (location.hash.indexOf("#token=") === 0) {
      $("pg-token").value = decodeURIComponent(location.hash.slice(7));
      runToken();
    }
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
})(typeof window !== "undefined" ? window : globalThis);
