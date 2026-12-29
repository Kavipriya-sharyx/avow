# Avow Registry 0.2: design

An open-source service that anyone can run. avowprotocol.dev runs a public instance. A registry is **never required** to verify an Avow signature (keys live on the operator's own domain). It adds what people and businesses need on top:

1. **Lookup:** find an agent by Avow ID, domain or phone/WhatsApp number ("which AI uses this number?").
2. **Assurance levels:** L0 self-asserted, L1 domain verified (automatic), L2/L3 organisation or regulated (checked by the registry operator).
3. **Verify codes:** an agent registers an Intent before a call or message and gets a 6-digit code. Anyone can check it at `/v/<code>`.
4. **Revocations:** mirrored status lists, so verifiers have one place to ask.
5. **Log heads:** operators publish the latest hash of each receipt chain (accountability anchor).
6. **Reports:** people can report an agent ("this call was a scam", "they ignored STOP").

## API (v1)

| Method | Path | Auth | What |
|---|---|---|---|
| POST | `/api/v1/cards` | the card's own signature, plus a domain JWKS check | Register or update an Agent Card. It is L1 if the operator domain's `/.well-known/avow/jwks.json` holds the signing key, otherwise L0. |
| GET | `/api/v1/cards/:id` | public | Card, level and status |
| GET | `/api/v1/agents?domain=&number=` | public | Search |
| POST | `/api/v1/intents` | the intent's signature (the agent's key from its registered card) | Store the intent and return `{ code, verify_url, expires_at }` |
| GET | `/api/v1/codes?limit=&before=` | `Authorization: Avow <request>`: a JWS (`typ` `avow-request+jwt`) signed with the agent key, `aud` = the registry URL, lives ≤ 5 min, single use (see `src/requests.ts`) | The agent's own code history, newest first: code, status, purpose, masked number, created/expires, lookups, reports. Private to the agent's owner. |
| GET | `/api/v1/verify/code/:code` | public, rate-limited | Plain-language result: who, for whom, why, what it may do, level, valid/expired/revoked |
| POST | `/api/v1/verify` | public | `{ jws }`: verify any Avow object and explain it |
| POST | `/api/v1/revocations` | signed by the original issuer | Revoke by `jti` |
| POST | `/api/v1/log-heads` | a receipt signed by the log owner | Record the latest receipt hash |
| POST | `/api/v1/reports` | public, rate-limited | Report an agent or a code |
| GET | `/.well-known/avow/jwks.json` | public | The registry's own keys (it signs level attestations) |
| GET | `/health` | public | Liveness |
| POST | `/api/v1/hit` | public, rate-limited | Website analytics: `{ path, ref?, lang? }` → 204. Daily counts only (see Analytics). |
| GET | `/admin` | page is public, data needs the admin token | Owner dashboard (one self-contained page). 404 unless `ADMIN_TOKEN_SHA256` is set. |
| GET | `/api/v1/admin/stats?days=30` | `Authorization: Bearer <admin token>` | Totals, per-day series per metric, breakdowns, top pages/referrers/languages/countries/operator domains, newest 20 cards and reports |
| GET | `/api/v1/admin/recent` | `Authorization: Bearer <admin token>` | Newest 20 cards and newest 20 reports (reason, target, time; never reporter data) |

## Rules
- **No accounts.** Writes are authenticated by Avow signatures only.
- **Privacy:**
  - the counterparty's phone or email is stored as a salted hash (never the raw value) and is never shown in full;
  - intents are deleted 90 days after they expire.
- **Abuse limits:** limits per IP and per issuer on writes and on lookups of codes; codes are random 6-digit numbers, unique while valid.
- **Storage:** an in-memory store for development and tests, and Postgres for production, behind one `Store` interface.
- **Stack:** Node 20+, Fastify, `@avowprotocol/sdk`, configured by environment variables, one Docker image.

## Analytics and owner dashboard
- **One table, counts only:** `avow_stats_daily (day, metric, key, count)`. Website metrics: `pageview` (key = path, query string dropped), `referrer` (key = referrer host name only, own host dropped), `lang` (2 letters), `country` (from a `CF-IPCountry` or `X-Country` header set by the proxy, skipped otherwise), `visitor` (key `all`). Usage counters: `card_registered` / `card_updated` (key = level), `intent_registered` (purpose), `code_lookup` (valid / expired / revoked / unknown), `verify_api` (typ, or `invalid`), `report` (reason), `revocation_sync` (operator domain), `log_head`.
- **Unique visitors without tracking:** a SHA-256 of (IP + user agent) with a random secret that is replaced at UTC midnight, kept in memory only. Nobody, including the registry operator, can link visitors across days. With several registry nodes, each counts its own visitors.
- **No cookies, no third-party scripts, no raw IPs, no phone numbers** in the statistics. Browsers that send `DNT: 1` or `Sec-GPC: 1` are not counted at all.
- Counting never breaks a request: a failure to write a counter is ignored.
- **Admin access:** the token itself is never stored; the registry keeps only its SHA-256 (`ADMIN_TOKEN_SHA256`) and compares hashes in constant time. 5 failed attempts per IP in 15 minutes → 429. Without the variable, `/admin` and `/api/v1/admin/*` answer 404. Admin responses carry `Cache-Control: no-store` and `X-Robots-Tag: noindex`; the page has a strict Content-Security-Policy (its own inline script and style by hash; it may call only this registry, `api.npmjs.org` and `api.github.com`, for npm downloads and GitHub stars).
