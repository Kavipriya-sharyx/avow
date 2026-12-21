# AP-0001: Actions for agents that operate apps, browsers and devices

- **Status:** Draft (not normative). Open for comment for at least 14 days once posted as an Avow Proposal issue (GOVERNANCE.md).
- **Targets:** Avow Core 0.3
- **Compatibility:** additive. Uses only what 0.2 already allows: open scope names (§6.1), unknown limits that delegated grants copy unchanged (§6.3), and receipts with `detail` and `evidence` (§8). No change to existing objects or verification.
- **Reference implementation:** `avow.guard` in the Python SDK (`packages/python/src/avow/guard/`).

## Problem

AI agents now drive browsers, desktop apps and phones: they open apps, click, type, submit forms, move files and pay. Avow 0.2 covers what an agent sends to another party (Envelopes, §7). It has no shared names for actions an agent takes *inside* an app or website that does not speak Avow. Without them, every tool that limits or records such actions invents its own words. Grants cannot then be written once and enforced everywhere.

## Proposal

### 1. Action scopes

Each action is a single scope (§6.1). Its resource names the place the action happens.

| Scope | Resource | Meaning |
|---|---|---|
| `browser.navigate:<host>` | host name, lower case, no port | Load a page on that host (typed, linked or redirected) |
| `browser.click:<host>` | host of the current page | Click or tap an element |
| `browser.type:<host>` | host of the current page | Enter text into a field |
| `browser.submit:<host>` | host of the current page | Submit a form or press Enter to send |
| `browser.upload:<host>` | host of the current page | Give the page a file |
| `browser.download:<host>` | host of the current page | Save a file from the page |
| `app.open:<app>` | app id: bundle id, package name or executable name | Start or bring an app to the front |
| `app.input:<app>` | app id | Click, tap or type in a native app |
| `app.submit:<app>` | app id | Send or confirm in a native app (Return, Send, OK) |
| `file.read:<label>` | operator-defined folder label | Read files in that folder |
| `file.write:<label>` | label | Create or change files |
| `file.delete:<label>` | label | Delete files |
| `shell.run` | none | Run a command |

Existing scopes keep their meaning: `payment.initiate` for any payment, `message.send` for sending a message, `data.read:<resource>` / `data.write:<resource>` for records in a system.

Resources are matched exactly, as in §6.1: `browser.navigate` covers every host, `browser.navigate:crm.example.com` covers only that host (not `www.crm.example.com`). Folder labels keep paths (with spaces and user names) out of signed objects. The enforcing software maps each label to real folders.

### 2. Limits

These limits go in a Grant's `limits` (§6.3). A verifier that does not know them treats them as unknown limits, so delegated grants copy them unchanged.

| Limit | Meaning | Stricter means |
|---|---|---|
| `deny` | scopes that are always refused, even when `scopes` covers them | a superset |
| `max_actions_per_minute` | actions of any kind in any 60-second window | lower or equal |
| `max_actions_per_day` | actions of any kind per calendar day in `hours.tz` (UTC when no `hours`) | lower or equal |

`hours` and `max_amount` apply to every action. `max_amount` applies to actions that move money (`payment.initiate`). `confirm` (§6.2) names actions that need a person's "yes" first. For these actions the person is the grant's principal or someone they name, not the website's owner.

### 3. Order of checks

The enforcing software (a "guard") checks each action before it happens, in this order. It stops at the first failure.

1. The guard has not been stopped (kill switch) → `stopped`
2. The effective grant has not expired and is not revoked → `expired` / `revoked`
3. The action is not covered by `deny` → `scope_denied`
4. The action is covered by `scopes` → `scope_denied`
5. Now is inside `hours` → `outside_hours`
6. The amount is within `max_amount`, in the same currency → `amount_exceeded`
7. The rate limits are not reached → `rate_limited` (new code)
8. If `confirm` covers the action, a person approves it first. If they decline or do not answer, the action is not taken → `not_confirmed` (new code)

### 4. Receipts

Every action the guard decides on produces a Receipt (§8) in the agent's own log (`log` = the agent's Avow ID):

- `action`: the scope, for example `browser.submit:pay.example.com`;
- `outcome`: `done`, `failed`, `denied` (blocked by a rule or not approved) or `cancelled`;
- `grant`: the hash of the leaf grant;
- `confirmed_by`: who approved, for confirmed actions;
- `detail`: `{"resource": …, "target": …, "code": …, "reason": …}`. `target` is a short description such as a button label. Typed text and file contents are never put in a receipt;
- `evidence`: `{"type": "screenshot.before" | "screenshot.after", "hash": "sha256:…"}`. Screenshots stay on the device; only their hashes are signed.

### 5. Telling third parties who is acting (optional)

A browser agent MAY add the HTTP headers of §9.1 (`Avow-Envelope`, `Avow-Intent`, `Avow-Grant`) to its requests, so a website that understands Avow knows which agent is visiting and for whom. Websites that do not understand Avow ignore them.

## Security and privacy

- A guard only constrains agents that go through it. Deployments SHOULD run agents where the guard is the only way to act: an agent-only browser profile, OS user or virtual machine, with real credentials held by the guard, not the agent.
- Receipts hold hashes, not screenshots or typed text.
- Host names in receipts can reveal browsing. Logs are the operator's, kept on the device or the operator's systems.

## Open questions

1. Should hosts allow a leading `*.` wildcard (`browser.navigate:*.example.com`)? That needs a change to §6.1 matching.
2. Should `max_actions_per_day` count denied actions?
3. A standard way to name the approver in `confirmed_by` when approval comes from a phone app.
