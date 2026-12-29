// Avow verify page.
// Talks to an Avow registry API:
//   GET  {base}/api/v1/verify/code/:code
//   POST {base}/api/v1/verify   { "jws": "..." }
// The base URL comes from <meta name="avow-api-base"> (empty = same origin).
// All text from the registry or a token is untrusted and is only ever inserted with textContent.
(function () {
  "use strict";

  var meta = document.querySelector('meta[name="avow-api-base"]');
  var API = ((meta && meta.content) || "").replace(/\/+$/, "");
  var TIMEOUT_MS = 10000;

  var form = document.getElementById("code-form");
  var codeInput = document.getElementById("code");
  var jwsInput = document.getElementById("jws");
  var jwsButton = document.getElementById("jws-submit");
  var tokenDetails = document.getElementById("token-details");
  var out = document.getElementById("result");
  if (!form || !out) return;

  var PURPOSES = {
    appointment: "An appointment",
    booking: "A booking",
    support: "Customer support",
    sales_followup: "Following up on something you asked about",
    sales_cold: "An unsolicited sales contact",
    payment_reminder: "A payment reminder",
    payment_collection: "Collecting a payment",
    payment_initiate: "Starting a payment",
    verification: "Verifying your identity or an action",
    notification: "A notification",
    survey: "A survey",
    recruitment: "Recruitment or a job application",
    delivery: "A delivery",
    claim: "A claim",
    emergency: "An emergency",
    government_service: "A government service",
    research: "Research",
    data_exchange: "Exchanging data between systems",
    delegation: "Acting on another agent's behalf"
  };
  var BASIS = {
    request: "You asked for this contact",
    consent: "You gave consent earlier",
    contract: "You have an existing relationship or contract",
    legal_obligation: "They are required to by law",
    vital_interest: "An emergency",
    legitimate_interest: "Their legitimate interest (you may object)"
  };
  var SCOPES = {
    "message.send": "Send you messages",
    "call.place": "Place calls",
    "booking.request": "Request a booking",
    "booking.create": "Make a booking",
    "callback.schedule": "Schedule a callback",
    "payment.initiate": "Start a payment",
    "payment.refund": "Issue a refund",
    "agent.delegate": "Pass tasks to another agent"
  };
  var LEVELS = {
    L0: "Self-asserted: signature valid, domain not checked",
    L1: "Domain verified",
    L2: "Organisation verified by the registry",
    L3: "Regulated: sector licence checked by the registry"
  };

  // ---------- helpers ----------
  function el(tag, attrs, children) {
    var n = document.createElement(tag);
    if (attrs) for (var k in attrs) {
      if (k === "class") n.className = attrs[k];
      else if (k === "text") n.textContent = attrs[k];
      else n.setAttribute(k, attrs[k]);
    }
    (children || []).forEach(function (c) {
      if (c == null || c === false) return;
      n.appendChild(typeof c === "string" ? document.createTextNode(c) : c);
    });
    return n;
  }
  function b64urlDecode(s) {
    s = s.replace(/-/g, "+").replace(/_/g, "/");
    while (s.length % 4) s += "=";
    var bin = atob(s);
    var bytes = new Uint8Array(bin.length);
    for (var i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
    return new TextDecoder().decode(bytes);
  }
  function isJws(s) { return typeof s === "string" && /^[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]*$/.test(s.trim()); }
  function decodeJws(s) {
    var p = s.trim().split(".");
    return { header: JSON.parse(b64urlDecode(p[0])), payload: JSON.parse(b64urlDecode(p[1])) };
  }
  function obj(x) {
    // Accept a payload object, { payload }, or a JWS string.
    if (!x) return null;
    if (typeof x === "string") { try { return isJws(x) ? decodeJws(x).payload : null; } catch (e) { return null; } }
    if (typeof x === "object") return x.payload && typeof x.payload === "object" ? x.payload : x;
    return null;
  }
  function str(x) { return typeof x === "string" ? x : x == null ? "" : String(x); }
  function name(party, fallbackId) {
    if (party && typeof party === "object") return str(party.name || party.id || party.domain);
    return str(party || fallbackId || "");
  }
  function maskValue(v) {
    v = str(v);
    if (v.length <= 4) return "••••";
    return v.slice(0, Math.min(3, v.length - 4)) + "••••" + v.slice(-2);
  }
  function fmtTime(sec) {
    if (typeof sec !== "number") return "";
    try { return new Date(sec * 1000).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" }); }
    catch (e) { return new Date(sec * 1000).toISOString(); }
  }
  function normaliseCode(v) { return str(v).replace(/[^0-9]/g, ""); }

  // ---------- rendering ----------
  var ICONS = {
    ok: '<svg class="result-icon" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="11" fill="var(--accent)"/><path d="m7 12.5 3.2 3.2L17.5 8.5" fill="none" stroke="var(--accent-ink)" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"/></svg>',
    warn: '<svg class="result-icon" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="11" fill="var(--gold)"/><path d="M12 6.5v7" stroke="var(--surface)" stroke-width="2.4" stroke-linecap="round"/><circle cx="12" cy="17.3" r="1.5" fill="var(--surface)"/></svg>',
    bad: '<svg class="result-icon" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="11" fill="var(--bad)"/><path d="m8 8 8 8M16 8l-8 8" stroke="var(--surface)" stroke-width="2.4" stroke-linecap="round"/></svg>'
  };
  function head(kind, title, text) {
    var h = el("div", { class: "result-head" });
    h.innerHTML = ICONS[kind]; // static markup only
    h.appendChild(el("div", null, [el("h2", { text: title, tabindex: "-1" }), text ? el("p", { text: text }) : null]));
    return h;
  }
  function show(card) {
    out.textContent = "";
    out.appendChild(card);
    var h = out.querySelector("h2");
    if (h) h.focus({ preventScroll: true });
    out.scrollIntoView({ behavior: "smooth", block: "start" });
  }
  function adviceBlock(extra) {
    var box = el("div", { class: "result-actions" }, [
      el("h3", { text: "What to do" }),
      el("p", { text: "Treat this contact as unverified. Don't share passwords, PINs, one-time codes or card details, and don't pay. If you want to continue, hang up and call the organisation on a number you already know." })
    ]);
    if (extra) box.appendChild(el("p", { class: "small muted", text: extra }));
    return box;
  }
  function loading(label) {
    out.textContent = "";
    out.appendChild(el("div", { class: "result-card" }, [
      el("div", { class: "result-head" }, [el("span", { class: "spinner", "aria-hidden": "true" }), el("div", null, [el("h2", { text: label })])])
    ]));
  }

  function showUnreachable(jws) {
    var card = el("div", { class: "result-card warn" }, [
      head("warn", "Registry not reachable", "We couldn't reach the Avow registry just now, so this could not be checked. That does not mean the contact is fake or genuine.")
    ]);
    if (jws) {
      try {
        var d = decodeJws(jws);
        var body = el("div", { class: "result-body" });
        body.appendChild(el("p", { class: "small", text: "Below is what the token says about itself. Its signature has NOT been checked, so anyone could have written it." }));
        body.appendChild(details(d.payload, null, null, true));
        card.appendChild(body);
      } catch (e) { /* not decodable */ }
    }
    card.appendChild(adviceBlock("You can also try again in a minute."));
    show(card);
  }

  function showNotFound(code) {
    show(el("div", { class: "result-card bad" }, [
      head("bad", "No match for " + code.slice(0, 3) + " " + code.slice(3), "No current call or message uses this code. Check the digits, or the code may have expired."),
      reportBox(code, true),
      adviceBlock()
    ]));
  }

  function showError(msg) {
    show(el("div", { class: "result-card warn" }, [head("warn", "Couldn't check this", msg), adviceBlock()]));
  }

  // Build the definition list for a result.
  function details(primary, data, level, unverified) {
    data = data || {};
    var card = obj(data.card || data.agent_card || data.agent || data.signer) || (primary && primary.kind ? primary : null);
    var intent = obj(data.intent) || (primary && (primary.purpose || primary.to) && !primary.kind ? primary : null);
    var grant = obj(data.grant) || (primary && primary.scopes ? primary : null);
    var wrap = el("div");

    var display = str((intent && intent.display) || (card && card.display) || (primary && primary.display) || data.display);
    if (display) wrap.appendChild(el("p", { class: "result-display", text: "“" + display + "”" }));

    var dl = el("dl", { class: "kv" });
    function row(k, v) { if (v == null || v === "" || (v.length === 0)) return; dl.appendChild(el("dt", { text: k })); dl.appendChild(typeof v === "string" ? el("dd", { text: v }) : el("dd", null, [v])); }

    if (card) {
      var who = str(card.name || card.sub);
      if (card.ai === true) who += " · AI agent";
      else if (card.kind === "machine") who += " · automated system";
      var op = name(card.operator);
      row("Who", who + (op ? " run by " + op : ""));
    } else if (primary && primary.iss) {
      row("Signed by", str(primary.iss));
    }
    var principal = card && card.principal ? name(card.principal) : "";
    var behalf = principal || str((intent && intent.on_behalf_of) || "");
    row("For", behalf);
    if (intent) {
      var why = str(intent.purpose_text) || PURPOSES[intent.purpose] || str(intent.purpose);
      row("Why", why);
      if (intent.basis) row("Basis", BASIS[intent.basis] || str(intent.basis));
      if (intent.channel) row("Channel", str(intent.channel));
      if (intent.to_hint) row("Contacting", str(intent.to_hint));
      else if (intent.to && (intent.to.value || intent.to.hash)) row("Contacting", intent.to.value ? maskValue(intent.to.value) : "a hashed " + str(intent.to.type || "contact"));
    }
    var scopes = (grant && grant.scopes) || (card && card.max_scopes) || null;
    if (scopes && scopes.length) {
      var ul = el("ul", { class: "scope-list" });
      scopes.forEach(function (s) { ul.appendChild(el("li", { text: SCOPES[s] || str(s) })); });
      if (grant && grant.confirm && grant.confirm.length) ul.appendChild(el("li", { class: "muted", text: "Asks for your “yes” before: " + grant.confirm.map(function (s) { return SCOPES[s] || s; }).join(", ") }));
      row(grant ? "May" : "May at most", ul);
    }
    if (grant && grant.display) row("Permission", str(grant.display));
    if (card && Array.isArray(card.channels)) {
      var nums = [];
      card.channels.forEach(function (c) { (c.numbers || []).forEach(function (n) { nums.push(str(c.type) + " " + str(n)); }); });
      if (nums.length) row("Uses numbers", nums.join(", "));
    }
    if (level) {
      var lv = el("span", { class: "level" }, [el("span", { class: "tag", text: level }), el("span", { text: LEVELS[level] || "" })]);
      row("Assurance", lv);
    } else if (!unverified) {
      row("Assurance", "Not stated by the registry");
    }
    var exp = (intent && intent.exp) || (primary && primary.exp);
    if (exp) row(exp * 1000 < Date.now() ? "Expired" : unverified ? "Expires" : "Valid until", fmtTime(exp));
    wrap.appendChild(dl);
    return wrap;
  }

  function actions(data) {
    var card = obj(data.card || data.agent_card || data.agent || data.signer) || {};
    var box = el("div", { class: "result-actions" }, [el("h3", { text: "Opt out or report" })]);
    var say = card.opt_out && card.opt_out.say ? str(card.opt_out.say) : "STOP";
    box.appendChild(el("p", { text: "To stop contact, say “" + say + "” on the call or reply " + say + " to the message." }));
    if (card.opt_out && /^https:\/\//.test(str(card.opt_out.url))) {
      box.appendChild(el("p", null, [el("a", { href: card.opt_out.url, rel: "noopener nofollow", text: "Opt out online" })]));
    }
    var email = card.contact && card.contact.email;
    if (email && /^[^\s@<>"]+@[^\s@<>"]+$/.test(email)) {
      box.appendChild(el("p", null, ["Questions or complaints: ", el("a", { href: "mailto:" + email, text: email })]));
    }
    if (data.report_url && /^https:\/\//.test(str(data.report_url))) {
      box.appendChild(el("p", null, [el("a", { href: data.report_url, rel: "noopener nofollow", text: "Report this contact to the registry" })]));
    }
    if (card.policy_url && /^https:\/\//.test(str(card.policy_url))) {
      box.appendChild(el("p", null, [el("a", { href: card.policy_url, rel: "noopener nofollow", text: "Their policies" })]));
    }
    return box;
  }

  var REPORT_REASONS = [
    ["scam", "Scam or fraud attempt"],
    ["impersonation", "Pretending to be someone else"],
    ["ignored_opt_out", "Kept contacting me after I said stop"],
    ["not_ai_disclosed", "Did not say it was an AI"],
    ["wrong_purpose", "The contact was not about what it said"],
    ["harassment", "Harassment or too many contacts"],
    ["other", "Something else"]
  ];

  // Report form: sends { target, reason, detail, from } to the registry. target is the verify code or the agent's Avow ID.
  // fake: the code is not registered, so the report is about a possible fake and can carry the caller's number.
  function reportBox(target, fake) {
    var box = el("div", { class: "result-actions report" });
    var open = el("button", { type: "button", class: "btn btn-report", "aria-expanded": "false", text: fake ? "Report this code" : "Report this contact" });
    var formEl = el("form", { class: "report-form", hidden: "hidden", novalidate: "novalidate" });
    var reason = el("select", { id: "report-reason", required: "required" }, [el("option", { value: "", text: "Choose a reason" })]);
    REPORT_REASONS.forEach(function (r) { reason.appendChild(el("option", { value: r[0], text: r[1] })); });
    var detail = el("textarea", { id: "report-detail", maxlength: "1000", rows: "3", placeholder: "What happened? (optional, no passwords or card numbers)" });
    var send = el("button", { type: "submit", class: "btn btn-primary", text: "Send report" });
    var msg = el("p", { class: "small", role: "status", "aria-live": "polite" });
    formEl.appendChild(el("label", { for: "report-reason", text: "Why are you reporting this?" }));
    formEl.appendChild(reason);
    var from = el("input", { id: "report-from", type: "tel", inputmode: "tel", autocomplete: "off", maxlength: "20", placeholder: "+91 98765 43210" });
    if (fake) {
      formEl.appendChild(el("label", { for: "report-from", text: "The number that called or messaged you (optional, with country code)" }));
      formEl.appendChild(from);
    }
    formEl.appendChild(el("label", { for: "report-detail", text: "Details" }));
    formEl.appendChild(detail);
    formEl.appendChild(el("p", { class: "small muted", text: fake
      ? "This code is not registered with Avow. Your report is kept to help spot scam numbers. Your own number and name are not sent."
      : "Reports are counted on this agent's public record. Your phone number and name are not sent." }));
    formEl.appendChild(send);
    formEl.appendChild(msg);
    box.appendChild(el("h3", { text: fake ? "Someone gave you this code?" : "Something wrong with this contact?" }));
    box.appendChild(open);
    box.appendChild(formEl);
    open.addEventListener("click", function () {
      formEl.hidden = !formEl.hidden;
      open.setAttribute("aria-expanded", String(!formEl.hidden));
      if (!formEl.hidden) reason.focus();
    });
    formEl.addEventListener("submit", function (e) {
      e.preventDefault();
      if (!reason.value) { msg.textContent = "Please choose a reason."; reason.focus(); return; }
      var fromVal = fake ? from.value.replace(/[\s().-]/g, "") : "";
      if (fromVal && !/^\+[1-9]\d{6,14}$/.test(fromVal)) { msg.textContent = "Please write the number with its country code, like +91 98765 43210, or leave it empty."; from.focus(); return; }
      send.disabled = true;
      msg.textContent = "Sending…";
      request(API + "/api/v1/reports", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(fromVal ? { target: target, reason: reason.value, detail: detail.value.trim().slice(0, 1000), from: fromVal } : { target: target, reason: reason.value, detail: detail.value.trim().slice(0, 1000) }) })
        .then(function (res) {
          if (res.status === 201) {
            formEl.textContent = "";
            formEl.appendChild(el("p", { role: "status", text: fake
              ? "Thank you. Your report is recorded and helps warn others about this number."
              : "Thank you. Your report is recorded and counted on this agent's public record." }));
            open.hidden = true;
            return;
          }
          send.disabled = false;
          msg.textContent = res.status === 429 ? "Too many reports from this connection. Please try again later."
            : res.status === 404 ? "The registry no longer knows this code or agent, so it can't take a report."
            : "The report could not be sent. Please try again.";
        }, function () { send.disabled = false; msg.textContent = "Could not reach the registry. Please try again."; });
    });
    return box;
  }

  function statusOf(data, primary) {
    var s = str(data.status || data.state || "").toLowerCase();
    var now = Date.now() / 1000;
    if (data.revoked === true || s === "revoked") return "revoked";
    var exp = primary && primary.exp;
    if (s === "expired" || (typeof exp === "number" && exp < now)) return "expired";
    if (data.valid === false || data.ok === false || s === "invalid" || s === "bad_signature" || s === "error") return "invalid";
    if (data.valid === true || data.ok === true || data.verified === true || s === "valid" || s === "ok" || s === "verified" || s === "active") return "valid";
    return "unknown";
  }

  function showResult(data, ctx) {
    var primary = obj(data.intent) || obj(data.payload) || obj(data.object) || obj(data.jws) || obj(data.card) || null;
    var level = str(data.assurance || data.level || data.assurance_level || (data.card && data.card.assurance) || (data.agent && data.agent.level) || (data.signer && data.signer.level) || "").toUpperCase();
    if (!/^L[0-3]$/.test(level)) level = "";
    var st = statusOf(data, primary);
    var reason = str(data.reason || data.error || data.message || "");
    var cfg = {
      valid: ["ok", "Verified", "This contact was declared and signed by the organisation below" + (level ? "." : ". The registry did not state an assurance level.")],
      expired: ["warn", "Expired", "This code or token was genuine but is no longer valid. If the contact is happening now, treat it as unverified."],
      revoked: ["bad", "Revoked", "The issuer has withdrawn this. Treat the contact as unverified." + (reason ? " Reason: " + reason : "")],
      invalid: ["bad", "Not valid", "The signature or contents did not check out." + (reason ? " " + reason : "")],
      unknown: ["warn", "Result unclear", "The registry answered, but did not say clearly whether this is valid."]
    }[st];
    // The registry's demo code: a fixed, fictional example. Say so loudly and never offer a report.
    var demo = data.demo === true && st === "valid";
    // L0 means only "signed with some key": nobody checked the organisation it names, so it must never look verified.
    var selfAsserted = st === "valid" && level === "L0" && !demo;
    if (selfAsserted) cfg = ["warn", "Signed, but not verified", "Nobody checked that this agent belongs to the organisation it names. Anyone can create one that claims any name, so this does not show who is really contacting you."];
    if (demo) cfg = ["ok", "Demo result: this is what a verified call looks like", "000 000 is Avow's demo code. It always shows the fictional agent below. No real call or message uses this code, so if someone gives it to you on a real call, hang up."];
    var card = el("div", { class: "result-card " + cfg[0] }, [head(cfg[0], cfg[1], cfg[2])]);
    var body = el("div", { class: "result-body" });
    // The agent's public report count (the registry sends it with every lookup).
    var nRep = typeof data.reports === "number" && isFinite(data.reports) && data.reports >= 0 ? Math.floor(data.reports) : null;
    if (nRep && !demo) {
      body.appendChild(el("p", { class: "result-reports", role: "note", text: "⚠ " + nRep + (nRep === 1 ? " person has" : " people have") + " reported this agent. Be careful: do not share codes, passwords or payment details." }));
    }
    body.appendChild(details(primary, data, level, st !== "valid" || selfAsserted));
    if (nRep === 0 && !demo && st === "valid" && !selfAsserted) body.appendChild(el("p", { class: "small muted", text: "No reports from the public about this agent so far." }));
    card.appendChild(body);
    // Report sits right under the result, where people look first. Only a registered agent can be reported:
    // the code itself, or the signer the registry knows. Never an unverified claim, and never the demo.
    var known = obj(data.agent) || obj(data.signer);
    var target = ctx && ctx.code ? ctx.code : (known && st !== "invalid" ? str(known.id) : "");
    if (target && !demo && st !== "unknown" && (ctx && ctx.code || st === "valid" || st === "revoked")) card.appendChild(reportBox(target));
    if (selfAsserted) {
      // Its links and contact details are the submitter's own claims, so don't present them as the organisation's.
      card.appendChild(adviceBlock());
    } else if (st === "valid") {
      card.appendChild(actions(data));
      card.appendChild(el("div", { class: "result-actions" }, [el("p", { class: "small muted", text: "Check that the number calling you is one of the numbers listed. A verified result never asks for passwords, PINs, one-time codes or payment." })]));
    } else {
      // Contact details from a revoked or invalid object could be an attacker's, so don't show them.
      if (st === "expired") card.appendChild(actions(data));
      card.appendChild(adviceBlock());
    }
    show(card);
  }

  function request(url, opts) {
    var ctrl = "AbortController" in window ? new AbortController() : null;
    var t = ctrl ? setTimeout(function () { ctrl.abort(); }, TIMEOUT_MS) : null;
    opts = opts || {};
    if (ctrl) opts.signal = ctrl.signal;
    opts.headers = Object.assign({ accept: "application/json" }, opts.headers || {});
    return fetch(url, opts).finally(function () { if (t) clearTimeout(t); });
  }

  function handle(res, ctx) {
    if (res.status === 404) return ctx.code ? showNotFound(ctx.code) : showError("The registry does not know this token.");
    if (res.status === 429) return showError("Too many checks from this connection. Please wait a minute and try again.");
    if (res.status >= 500) return showUnreachable(ctx.jws);
    return res.json().then(function (data) {
      if (!data || typeof data !== "object") return showError("The registry sent an answer this page doesn't understand.");
      if (res.status === 410 && !data.status) data.status = "expired";
      if (res.status >= 400 && res.status !== 410 && data.valid == null && !data.status) data.valid = false;
      showResult(data, ctx);
    }, function () {
      res.ok ? showError("The registry sent an answer this page doesn't understand.") : showUnreachable(ctx.jws);
    });
  }

  function checkCode(code) {
    code = normaliseCode(code);
    if (code.length !== 6) {
      showError("A verify code has exactly 6 digits. You entered " + code.length + ".");
      codeInput.focus();
      return;
    }
    loading("Checking " + code.slice(0, 3) + " " + code.slice(3) + "…");
    request(API + "/api/v1/verify/code/" + encodeURIComponent(code))
      .then(function (res) { return handle(res, { code: code }); }, function () { showUnreachable(null); });
  }

  function checkJws(jws) {
    jws = str(jws).trim();
    if (!isJws(jws)) { showError("That doesn't look like an Avow token. It should be three parts separated by dots, starting with “eyJ”."); return; }
    loading("Checking token…");
    request(API + "/api/v1/verify", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ jws: jws }) })
      .then(function (res) { return handle(res, { jws: jws }); }, function () { showUnreachable(jws); });
  }

  // ---------- wiring ----------
  codeInput.addEventListener("input", function () {
    var d = normaliseCode(codeInput.value).slice(0, 6);
    var formatted = d.length > 3 ? d.slice(0, 3) + " " + d.slice(3) : d;
    if (codeInput.value !== formatted) codeInput.value = formatted;
  });
  form.addEventListener("submit", function (e) {
    e.preventDefault();
    var code = normaliseCode(codeInput.value);
    if (!code && jwsInput && jwsInput.value.trim()) return checkJws(jwsInput.value);
    history.replaceState(null, "", "/v/" + (code.length === 6 ? code : ""));
    checkCode(code);
  });
  if (jwsButton) jwsButton.addEventListener("click", function () { checkJws(jwsInput.value); });
  // One click to the demo result, without leaving the page (the link still works without JavaScript).
  var demoButton = document.getElementById("try-demo");
  if (demoButton) demoButton.addEventListener("click", function (e) {
    e.preventDefault();
    codeInput.value = "000 000";
    history.replaceState(null, "", "/v/000000");
    checkCode("000000");
  });

  // Deep links: /v/482913, /v/?code=482913, /verify?code=482913, #jws=<token>
  var m = location.pathname.match(/\/v\/(\d{3}[\s-]?\d{3})\/?$/) || null;
  var qp = new URLSearchParams(location.search);
  var initial = m ? m[1] : qp.get("code");
  var hashJws = location.hash.indexOf("#jws=") === 0 ? decodeURIComponent(location.hash.slice(5)) : "";
  if (initial) {
    codeInput.value = normaliseCode(initial).replace(/^(\d{3})(\d)/, "$1 $2");
    checkCode(initial);
  } else if (hashJws) {
    if (tokenDetails) tokenDetails.open = true;
    jwsInput.value = hashJws;
    checkJws(hashJws);
  }
})();
