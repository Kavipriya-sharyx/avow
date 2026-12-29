import { createHash, timingSafeEqual } from 'node:crypto';
import Fastify, { type FastifyInstance, type FastifyReply, type FastifyRequest } from 'fastify';
import {
  SUPPORTED_VERSIONS, cardKeyResolver, chainResolvers, decode, findKey, hash, parseAvowId, staticResolver, thumbprint, tryVerify, verifyReceiptChain,
  type CardPayload, type IntentPayload, type KeyResolver, type ReceiptPayload,
} from '@avowprotocol/sdk';
import { newCode, spacedCode } from './codes.js';
import { rateLimiter } from './limits.js';
import { replayGuard, verifyRequest } from './requests.js';
import { ADMIN_CSP, ADMIN_PAGE } from './admin-page.js';
import { optedOut, parseHit, visitorCounter } from './analytics.js';
import { utcDay, type CardRecord, type Level, type StatRow, type Store } from './store.js';

export interface RegistryOptions {
  store: Store;
  /** Finds operator keys (normally the SDK's wellKnownResolver). */
  resolveKey: KeyResolver;
  /** Fetches an operator's revocation list (`/.well-known/avow/revoked.json`); returns revoked jtis. */
  fetchRevocations?: (domain: string) => Promise<{ jti: string; at?: number; reason?: string }[]>;
  /** Public base URL of the registry, e.g. https://avowprotocol.dev */
  publicUrl: string;
  /** Base URL of the verify page, for verify links (default: publicUrl, as in production where both share one domain). */
  verifyUrl?: string;
  /** Secret salt for hashing counterparty numbers and IPs (never logged). */
  salt: string;
  /** The registry's own public JWK set, served at /.well-known/avow/jwks.json. */
  jwks?: { keys: Record<string, unknown>[] };
  /** Origins allowed to call the API from a browser ("*" for any). */
  corsOrigins?: string[];
  /** Hex SHA-256 of the owner's admin token. Without it the admin dashboard and its API answer 404. */
  adminTokenSha256?: string;
  now?: () => number;
  logger?: boolean;
}

const MAX_BODY = 64 * 1024;
const MAX_INTENT_SECONDS = 7 * 86400;
/** Usage counters the dashboard charts per day, besides website metrics. */
export const USAGE_METRICS = ['visitor', 'pageview', 'card_registered', 'card_updated', 'intent_registered', 'code_lookup', 'verify_api', 'report', 'report_fake_code', 'revocation_sync', 'log_head'] as const;
/** A code no real intent can get (newCode() starts at 100000): it always answers with a fixed, clearly labelled demo. */
export const DEMO_CODE = '000000';

/** The demo answer: a fictional agent, so anyone can see what a verified result looks like. Never stored, never reportable. */
export function demoResult(t: number) {
  const issued = t - (t % 1800);
  return {
    status: 'valid' as const,
    demo: true,
    message: 'This is the Avow demo code. It always shows the fictional agent below so you can see what a verified result looks like. No real call or message uses this code.',
    agent: {
      id: 'avow:northwind.example:agent:mira', name: 'Mira (demo)', description: 'A fictional AI assistant used to show how Avow verification works.', ai: true, model_disclosure: null,
      operator: { id: 'avow:northwind.example:org:northwind', name: 'Northwind Clinic (demo)' }, principal: null, level: 'L0' as Level, revoked: false, version: null,
      instructions_hash: null, channels: [{ type: 'voice', numbers: ['+447700900123'] }], purposes: ['appointment'], max_scopes: ['message.send'],
      policy_url: null, contact: null, opt_out: null, display: 'Mira is a demo AI assistant for the fictional Northwind Clinic.', updated_at: issued,
    },
    intent: {
      purpose: 'appointment', purpose_text: 'Demo: confirming a (fictional) appointment on Friday.', display: null, basis: 'contract', channel: 'voice',
      on_behalf_of: 'avow:northwind.example:org:northwind', to_hint: maskNumber('+447700900456'), issued_at: issued, expires_at: issued + 3600,
    },
    reports: 0,
  };
}

const REPORT_REASONS = ['scam', 'impersonation', 'ignored_opt_out', 'not_ai_disclosed', 'wrong_purpose', 'harassment', 'other'] as const;

/** Numbers a card lists for its phone and messaging channels, in E.164. */
export function cardNumbers(card: CardPayload): string[] {
  const out = new Set<string>();
  for (const ch of card.channels ?? []) for (const n of (ch as { numbers?: string[] }).numbers ?? []) if (/^\+[1-9]\d{6,14}$/.test(n)) out.add(n);
  return [...out];
}

/** "+447700900123" → "+4477•••••123": enough for the person to recognise their own number, never the full value. */
export function maskNumber(n: string): string {
  return n.length < 8 ? '•••' : `${n.slice(0, 5)}${'•'.repeat(Math.max(3, n.length - 8))}${n.slice(-3)}`;
}

/** What a person sees for an agent: plain language, no keys. */
function publicAgent(c: CardRecord) {
  const p = c.payload as CardPayload;
  return {
    id: c.id, name: p.name, description: p.description ?? null, ai: p.ai, model_disclosure: p.model_disclosure ?? null,
    operator: p.operator, principal: p.principal ?? null, level: c.level, revoked: c.revoked, version: p.version ?? null,
    instructions_hash: p.instructions_hash ?? null, channels: p.channels ?? [], purposes: p.purposes, max_scopes: p.max_scopes,
    policy_url: p.policy_url ?? null, contact: p.contact ?? null, opt_out: p.opt_out ?? null, display: p.display ?? null, updated_at: c.updatedAt,
  };
}

export function buildRegistry(o: RegistryOptions): FastifyInstance {
  const app = Fastify({ logger: o.logger ?? false, bodyLimit: MAX_BODY, trustProxy: true });
  const now = o.now ?? (() => Math.floor(Date.now() / 1000));
  const salted = (v: string) => `sha256:${createHash('sha256').update(`${o.salt}|${v}`).digest('base64url')}`;
  const ipOf = (req: FastifyRequest) => salted(`ip:${req.ip}`);
  const writeLimit = rateLimiter(60, 60);       // per IP, per minute
  const issuerLimit = rateLimiter(600, 60);     // intents per issuer, per minute
  const lookupLimit = rateLimiter(30, 60);      // verify-code lookups per IP, per minute
  const reportLimit = rateLimiter(10, 3600);    // reports per IP, per hour
  const hitLimit = rateLimiter(60, 60);         // analytics hits per IP, per minute
  const historyLimit = rateLimiter(30, 60);     // code-history reads per IP, per minute
  const freshRequest = replayGuard();
  const adminFailures = new Map<string, { n: number; until: number }>(); // failed admin logins per IP, 15 minutes
  const seenVisitor = visitorCounter();
  const ownHosts = (() => { try { return [new URL(o.publicUrl).hostname]; } catch { return []; } })();
  const adminHash = /^[0-9a-f]{64}$/i.test(o.adminTokenSha256 ?? '') ? Buffer.from(o.adminTokenSha256!, 'hex') : null;

  /** Adds 1 to a daily counter. Statistics never break or slow down the request they describe. */
  const bump = (metric: string, key: string) => {
    try { o.store.bump(metric, key || 'none', utcDay(now())).catch(() => undefined); } catch { /* ignore */ }
  };

  /** Keys of registered agents first (their cards are already verified), then the operator's domain. */
  const keysFor = (extra: CardPayload[] = []): KeyResolver => chainResolvers(cardKeyResolver(extra), async (iss, kid) => {
    const c = await o.store.getCard(iss);
    if (c && !c.revoked) {
      const k = await cardKeyResolver(c.payload as CardPayload)(iss, kid);
      if (k) return k;
    }
    return o.resolveKey(iss, kid);
  });
  /** Revoked only if the signer's own domain published the revocation: another domain listing the jti changes nothing. */
  const revokedFor = (iss: string, jti: string) => o.store.isRevoked(jti, `avow:${parseAvowId(iss)?.domain ?? ''}`);
  const isRevoked = async (iss: string, jti: string) => Boolean(await revokedFor(iss, jti));

  app.addHook('onRequest', async (req, reply) => {
    const origin = req.headers.origin;
    const allowed = o.corsOrigins ?? [];
    if (origin && (allowed.includes('*') || allowed.includes(origin))) {
      reply.header('access-control-allow-origin', allowed.includes('*') ? '*' : origin);
      reply.header('vary', 'origin');
      reply.header('access-control-allow-methods', 'GET, POST, OPTIONS');
      reply.header('access-control-allow-headers', 'content-type');
    }
    reply.header('x-content-type-options', 'nosniff');
    if (req.method === 'OPTIONS') return reply.code(204).send();
  });

  const bad = (code: number, error: string, detail?: string) => ({ code, body: { error, ...(detail ? { detail } : {}) } });
  const jwsOf = (body: unknown): string | null => {
    const v = (body as { jws?: unknown } | null)?.jws;
    return typeof v === 'string' && v.length < MAX_BODY ? v.trim() : null;
  };

  app.get('/health', async () => ({ ok: true, version: 'avow-registry/0.2', accepts: SUPPORTED_VERSIONS, time: now() }));
  app.get('/.well-known/avow/jwks.json', async (_req, reply) => reply.header('cache-control', 'public, max-age=300').send(o.jwks ?? { keys: [] }));

  // ---- Agent Cards -------------------------------------------------------------------------------------------------
  app.post('/api/v1/cards', async (req, reply) => {
    if (!writeLimit(ipOf(req))) return reply.code(429).send({ error: 'too_many_requests' });
    const jws = jwsOf(req.body);
    if (!jws) return reply.code(400).send({ error: 'bad_request', detail: 'send { "jws": "<signed agent card>" }' });
    let payload: CardPayload;
    try {
      const d = decode<CardPayload>(jws);
      if (d.header.typ !== 'avow-card+jwt') return reply.code(400).send({ error: 'wrong_type', detail: `expected avow-card+jwt, got ${d.header.typ}` });
      payload = d.payload;
    } catch (e) {
      return reply.code(400).send({ error: 'malformed', detail: (e as Error).message });
    }
    const operator = parseAvowId(payload.iss);
    if (!operator) return reply.code(400).send({ error: 'bad_issuer', detail: 'iss must be an Avow ID like avow:example.com:org:example' });
    // L1: the signing key is published on the operator's own domain.
    const domainCheck = await tryVerify(jws, { resolveKey: o.resolveKey, expectTyp: 'avow-card+jwt', now: now(), isRevoked });
    let level: Level = 'L1';
    let ownerKey: string | null = null;
    if (!domainCheck.ok) {
      // L0: self-asserted, signed with keys the submitter supplies. Shown to people as "not verified".
      const supplied = (req.body as { jwks?: { keys?: unknown[] } }).jwks;
      if (!supplied?.keys?.length) {
        return reply.code(401).send({ error: domainCheck.code, detail: `${domainCheck.reason}. Publish your key at https://${operator.domain}/.well-known/avow/jwks.json (level L1), or send "jwks" with the request to register as self-asserted (level L0).` });
      }
      const selfCheck = await tryVerify(jws, { resolveKey: staticResolver({ [payload.iss]: supplied as never }), expectTyp: 'avow-card+jwt', now: now() });
      if (!selfCheck.ok) return reply.code(401).send({ error: selfCheck.code, detail: selfCheck.reason });
      level = 'L0';
      // Pin the real key (its thumbprint, not its self-chosen "kid" label): only that key may update this L0 card.
      const used = await findKey(supplied as never, decode(jws).header.kid as string);
      ownerKey = used ? await thumbprint(used) : null;
      if (!ownerKey) return reply.code(401).send({ error: 'unknown_key', detail: 'the signing key is not in the supplied jwks' });
    }
    const existing = await o.store.getCard(payload.sub);
    if (existing && existing.level === 'L0' && level === 'L0') {
      // Older records have no pin: SDK keys use the thumbprint as kid, so the original card's kid is the pin.
      const pinned = existing.ownerKey ?? (decode(existing.jws).header.kid as string | undefined);
      if (pinned !== ownerKey) {
        return reply.code(409).send({ error: 'key_mismatch', detail: `this self-asserted agent was registered with another key. Sign the update with the original operator key, or publish your key at https://${operator.domain}/.well-known/avow/jwks.json to prove you own the domain (level L1).` });
      }
    }
    if (existing && existing.domain !== operator.domain) return reply.code(409).send({ error: 'id_taken', detail: 'this agent ID is registered by another operator' });
    if (existing && existing.level !== 'L0' && level === 'L0') return reply.code(409).send({ error: 'downgrade', detail: 'this agent is domain-verified; update it with a key from the domain' });
    const rec: CardRecord = {
      id: payload.sub, domain: operator.domain, jws, payload: payload as never, numbers: cardNumbers(payload), revoked: false, updatedAt: now(),
      level: existing && (existing.level === 'L2' || existing.level === 'L3') && level === 'L1' ? existing.level : level,
      ownerKey,
    };
    rec.createdAt = existing?.createdAt ?? now();
    await o.store.putCard(rec);
    bump(existing ? 'card_updated' : 'card_registered', rec.level);
    return reply.code(existing ? 200 : 201).send({ id: rec.id, level: rec.level, numbers: rec.numbers, url: `${o.publicUrl}/api/v1/cards/${encodeURIComponent(rec.id)}` });
  });

  app.get<{ Params: { id: string } }>('/api/v1/cards/:id', async (req, reply) => {
    const c = await o.store.getCard(req.params.id);
    if (!c) return reply.code(404).send({ error: 'not_found' });
    return { agent: publicAgent(c), jws: c.jws, reports: await o.store.countReports(c.id) };
  });

  app.get<{ Querystring: { domain?: string; number?: string; limit?: string } }>('/api/v1/agents', async (req, reply) => {
    const { domain, number } = req.query;
    if (!domain && !number) return reply.code(400).send({ error: 'bad_request', detail: 'search by ?domain= or ?number= (E.164, e.g. +447700900123)' });
    if (number && !/^\+[1-9]\d{6,14}$/.test(number)) return reply.code(400).send({ error: 'bad_number', detail: 'use E.164, e.g. +447700900123' });
    const limit = Math.min(Math.max(Number(req.query.limit ?? 20) || 20, 1), 100);
    const cards = await o.store.findCards({ domain: domain?.toLowerCase(), number, limit });
    return { agents: cards.map(publicAgent) };
  });

  // ---- Intents and verify codes ------------------------------------------------------------------------------------
  app.post('/api/v1/intents', async (req, reply) => {
    if (!writeLimit(ipOf(req))) return reply.code(429).send({ error: 'too_many_requests' });
    const jws = jwsOf(req.body);
    if (!jws) return reply.code(400).send({ error: 'bad_request', detail: 'send { "jws": "<signed intent>" }' });
    let iss: string;
    try { iss = decode<IntentPayload>(jws).payload.iss; } catch (e) { return reply.code(400).send({ error: 'malformed', detail: (e as Error).message }); }
    const card = await o.store.getCard(iss);
    if (!card) return reply.code(404).send({ error: 'unknown_agent', detail: `register the Agent Card for ${iss} first (POST /api/v1/cards)` });
    if (card.revoked) return reply.code(403).send({ error: 'revoked', detail: 'this agent card is revoked' });
    if (!issuerLimit(iss)) return reply.code(429).send({ error: 'too_many_requests' });
    const v = await tryVerify(jws, { resolveKey: keysFor(), expectTyp: 'avow-intent+jwt', now: now(), isRevoked });
    if (!v.ok) return reply.code(v.code === 'revoked' ? 403 : 401).send({ error: v.code, detail: v.reason });
    const p = v.payload as IntentPayload;
    const cp = card.payload as CardPayload;
    if (!cp.purposes.includes(p.purpose)) return reply.code(403).send({ error: 'purpose_not_allowed', detail: `the card allows: ${cp.purposes.join(', ')}` });
    if (p.exp - now() > MAX_INTENT_SECONDS) return reply.code(400).send({ error: 'too_long', detail: 'an intent registered for a verify code may last at most 7 days' });
    // The person's number or address is never stored: only a salted hash, plus a masked hint for phone numbers.
    const to = p.to as { type: string; value?: string; hash?: string };
    const stored = {
      ...p,
      to: { type: to.type, hash: to.hash ?? (to.value ? salted(`${to.type}:${to.value}`) : null), hint: to.type === 'tel' || to.type === 'whatsapp' ? (to.value ? maskNumber(to.value) : null) : null },
    };
    const existing = await o.store.getIntentByJti(p.jti);
    if (existing) return { code: existing.code, spoken: spacedCode(existing.code), verify_url: `${o.verifyUrl ?? o.publicUrl}/v/${existing.code}`, expires_at: existing.expiresAt };
    for (let i = 0; i < 8; i++) {
      const code = newCode();
      // The signed intent is not kept: it contains the person's number. Its verified payload (number hashed) is enough.
      if (await o.store.putIntent({ code, jti: p.jti, iss, jws: '', payload: stored, expiresAt: p.exp, createdAt: now() })) {
        bump('intent_registered', String(p.purpose).slice(0, 64));
        return reply.code(201).send({ code, spoken: spacedCode(code), verify_url: `${o.verifyUrl ?? o.publicUrl}/v/${code}`, expires_at: p.exp });
      }
    }
    return reply.code(503).send({ error: 'no_code', detail: 'could not allocate a verify code, try again' });
  });

  app.get<{ Params: { code: string } }>('/api/v1/verify/code/:code', async (req, reply) => {
    if (!lookupLimit(ipOf(req))) return reply.code(429).send({ error: 'too_many_requests' });
    const code = req.params.code.replace(/\D/g, '');
    if (!/^\d{6}$/.test(code)) return reply.code(400).send({ error: 'bad_code', detail: 'a verify code has 6 digits' });
    if (code === DEMO_CODE) { bump('code_lookup', 'demo'); return demoResult(now()); }
    const intent = await o.store.getIntentByCode(code, now());
    if (!intent) bump('code_lookup', 'unknown');
    if (!intent) return reply.code(404).send({ status: 'unknown', message: 'No AI agent registered this code. If someone gave you this code on a call, be careful: it may not be genuine.' });
    const card = await o.store.getCard(intent.iss);
    const p = intent.payload as IntentPayload & { to: { type: string; hint: string | null } };
    const revoked = (await revokedFor(intent.iss, intent.jti)) ?? (card ? await revokedFor(card.id, (card.payload as CardPayload).jti) : null);
    const status = !card || card.revoked || revoked ? 'revoked' : intent.expiresAt < now() ? 'expired' : 'valid';
    bump('code_lookup', status);
    o.store.countIntent(intent.jti, 'lookups').catch(() => undefined);
    return {
      status,
      message: status === 'valid' ? 'This code was registered by the AI agent below for this contact.'
        : status === 'expired' ? 'This code was genuine but has expired.' : 'This agent or contact has been revoked by its operator. Do not continue.',
      agent: card ? publicAgent(card) : null,
      intent: {
        purpose: p.purpose, purpose_text: p.purpose_text ?? null, display: p.display ?? null, basis: p.basis ?? null, channel: p.channel ?? null,
        on_behalf_of: p.on_behalf_of ?? null, to_hint: p.to?.hint ?? null, issued_at: p.iat, expires_at: p.exp,
      },
      reports: card ? await o.store.countReports(card.id) : 0,
    };
  });

  /**
   * The owner's code history: every code the agent registered (kept 90 days after it ends), with its
   * status, times, and how often it was checked and reported. Private: the request must be signed
   * with the agent's own key (see requests.ts), so nobody else can see who an agent has contacted.
   */
  app.get<{ Querystring: { limit?: string; before?: string } }>('/api/v1/codes', async (req, reply) => {
    if (!historyLimit(ipOf(req))) return reply.code(429).send({ error: 'too_many_requests' });
    const t = now();
    const auth = await verifyRequest(req.headers.authorization, { resolveKey: keysFor(), audience: o.publicUrl, now: t, fresh: freshRequest });
    if (!auth.ok) return reply.code(401).send({ error: auth.error, detail: auth.detail });
    const card = await o.store.getCard(auth.iss);
    if (!card) return reply.code(404).send({ error: 'unknown_agent', detail: `no Agent Card registered for ${auth.iss}` });
    const limit = Math.min(Math.max(Number(req.query.limit ?? 50) || 50, 1), 100);
    const before = req.query.before !== undefined && /^\d{1,12}$/.test(req.query.before) ? Number(req.query.before) : undefined;
    const rows = await o.store.listIntents(auth.iss, limit, before);
    const codes = await Promise.all(rows.map(async (i) => {
      const p = i.payload as IntentPayload & { to?: { hint?: string | null } };
      const status = card.revoked || (await revokedFor(i.iss, i.jti)) ? 'revoked' : i.expiresAt < t ? 'expired' : 'valid';
      return {
        code: i.code, status, purpose: p.purpose, purpose_text: p.purpose_text ?? null, channel: p.channel ?? null, to_hint: p.to?.hint ?? null,
        created_at: i.createdAt, expires_at: i.expiresAt, lookups: i.lookups ?? 0, reports: i.reports ?? 0,
      };
    }));
    bump('code_history', 'read');
    return { agent: { id: card.id, name: (card.payload as CardPayload).name, revoked: card.revoked }, codes, next_before: rows.length === limit ? rows[rows.length - 1].createdAt : null };
  });

  /** Explains any Avow object: valid or not, who signed it, what it says. */
  app.post('/api/v1/verify', async (req, reply) => {
    if (!lookupLimit(ipOf(req))) return reply.code(429).send({ error: 'too_many_requests' });
    const jws = jwsOf(req.body);
    if (!jws) return reply.code(400).send({ error: 'bad_request', detail: 'send { "jws": "<any avow object>" }' });
    let decoded: ReturnType<typeof decode>;
    try { decoded = decode(jws); } catch (e) { bump('verify_api', 'invalid'); return reply.code(400).send({ valid: false, error: 'malformed', detail: (e as Error).message }); }
    const v = await tryVerify(jws, { resolveKey: keysFor(), now: now(), isRevoked });
    const signer = await o.store.getCard((decoded.payload as { iss: string }).iss);
    bump('verify_api', v.ok ? String(decoded.header.typ ?? 'unknown').slice(0, 64) : 'invalid');
    return {
      valid: v.ok, ...(v.ok ? {} : { error: v.code, detail: v.reason }),
      typ: decoded.header.typ, issuer: (decoded.payload as { iss: string }).iss,
      signer: signer ? publicAgent(signer) : null,
      payload: decoded.payload,
    };
  });

  // ---- Revocations, log heads, reports ------------------------------------------------------------------------------
  /** Pulls an operator's revocation list from its own domain: publishing it there is the proof of authority. */
  app.post('/api/v1/revocations/sync', async (req, reply) => {
    if (!writeLimit(ipOf(req))) return reply.code(429).send({ error: 'too_many_requests' });
    const domain = String((req.body as { domain?: unknown } | null)?.domain ?? '').toLowerCase().trim();
    if (!/^[a-z0-9.-]+\.[a-z]{2,}$/.test(domain)) return reply.code(400).send({ error: 'bad_domain' });
    if (!o.fetchRevocations) return reply.code(501).send({ error: 'not_configured' });
    let list: { jti: string; at?: number; reason?: string }[];
    try { list = await o.fetchRevocations(domain); } catch (e) { return reply.code(502).send({ error: 'fetch_failed', detail: (e as Error).message }); }
    let cards = 0;
    for (const r of list.slice(0, 10_000)) {
      if (typeof r?.jti !== 'string') continue;
      await o.store.revoke({ jti: r.jti, iss: `avow:${domain}`, at: r.at ?? now(), reason: r.reason ?? null });
      for (const c of await o.store.findCards({ domain, limit: 1000 })) if ((c.payload as CardPayload).jti === r.jti) { await o.store.setCardRevoked(c.id, true); cards++; }
    }
    bump('revocation_sync', domain);
    return { domain, revoked: list.length, cards_revoked: cards };
  });

  app.post('/api/v1/log-heads', async (req, reply) => {
    if (!writeLimit(ipOf(req))) return reply.code(429).send({ error: 'too_many_requests' });
    const jws = jwsOf(req.body);
    if (!jws) return reply.code(400).send({ error: 'bad_request', detail: 'send { "jws": "<latest receipt of the log>" }' });
    const v = await tryVerify(jws, { resolveKey: keysFor(), expectTyp: 'avow-receipt+jwt', now: now() });
    if (!v.ok) return reply.code(401).send({ error: v.code, detail: v.reason });
    const r = v.payload as ReceiptPayload;
    if (r.log !== r.iss) return reply.code(403).send({ error: 'not_log_owner', detail: 'a log head must be signed by the log owner' });
    const h = { log: r.log, seq: r.seq, hash: await hash(jws), at: now() };
    const saved = await o.store.putLogHead(h);
    if (!saved.ok) return reply.code(409).send({ error: 'stale', detail: saved.reason });
    bump('log_head', 'all');
    return reply.code(201).send(h);
  });

  app.get<{ Querystring: { log?: string } }>('/api/v1/log-heads', async (req, reply) => {
    if (!req.query.log) return reply.code(400).send({ error: 'bad_request', detail: '?log=<avow id>' });
    const h = await o.store.getLogHead(req.query.log);
    return h ?? reply.code(404).send({ error: 'not_found' });
  });

  /** Checks a set of receipts against the published head: proves nothing was removed or rewritten. */
  app.post('/api/v1/receipts/check', async (req, reply) => {
    const receipts = (req.body as { receipts?: unknown } | null)?.receipts;
    if (!Array.isArray(receipts) || !receipts.length || receipts.length > 1000 || receipts.some((r) => typeof r !== 'string')) return reply.code(400).send({ error: 'bad_request', detail: 'send { "receipts": ["<jws>", ...] } (oldest first, at most 1000)' });
    const chain = await verifyReceiptChain(receipts as string[], { resolveKey: keysFor(), now: now() });
    const log = (decode<ReceiptPayload>(receipts[0] as string).payload).log;
    const head = await o.store.getLogHead(log);
    return { ...chain, published_head: head, matches_published_head: Boolean(head && chain.ok && (chain as { head?: string }).head === head.hash) };
  });

  app.post('/api/v1/reports', async (req, reply) => {
    if (!reportLimit(ipOf(req))) return reply.code(429).send({ error: 'too_many_requests' });
    const b = (req.body ?? {}) as { target?: unknown; reason?: unknown; detail?: unknown; from?: unknown };
    const target = typeof b.target === 'string' ? b.target.trim().slice(0, 200) : '';
    const reason = String(b.reason ?? '');
    if (!target) return reply.code(400).send({ error: 'bad_request', detail: 'target: an agent ID or a verify code' });
    if (!(REPORT_REASONS as readonly string[]).includes(reason)) return reply.code(400).send({ error: 'bad_reason', detail: `one of: ${REPORT_REASONS.join(', ')}` });
    // The number that contacted the person (optional): the caller's, never the reporter's.
    const from = typeof b.from === 'string' ? b.from.replace(/[\s().-]/g, '') : '';
    if (from && !/^\+[1-9]\d{6,14}$/.test(from)) return reply.code(400).send({ error: 'bad_number', detail: 'from: the number that contacted you, in E.164 form, e.g. +919876543210' });
    const text = typeof b.detail === 'string' ? b.detail.slice(0, 1000) : '';
    const detail = [from ? `from ${from}` : '', text].filter(Boolean).join(' | ') || null;
    let agentId = target;
    let fake = false;
    const digits = target.replace(/\s/g, '');
    if (digits === DEMO_CODE) return reply.code(400).send({ error: 'demo_code', detail: 'this is the demo code: there is nothing to report' });
    if (/^\d{6}$/.test(digits)) {
      const i = await o.store.getIntentByCode(digits, now());
      // A code nobody registered (or that has expired) is reported as a possible fake, so scam
      // numbers and patterns can be spotted. It is never linked to any agent.
      if (i) { agentId = i.iss; o.store.countIntent(i.jti, 'reports').catch(() => undefined); }
      else { agentId = `code:${digits}`; fake = true; }
    } else if (!(await o.store.getCard(target))) return reply.code(404).send({ error: 'unknown_agent' });
    bump('report', reason);
    if (fake) bump('report_fake_code', reason);
    await o.store.addReport({ target: agentId, reason, detail, at: now(), ipHash: ipOf(req) });
    return reply.code(201).send(fake
      ? { ok: true, fake_code: true, message: 'Thank you. This code is not registered with Avow. Your report is kept to help spot scam numbers.' }
      : { ok: true, message: 'Thank you. The report is recorded and shown on this agent\'s page.' });
  });

  // ---- Website analytics -------------------------------------------------------------------------------------------
  /** Counts a page view. Daily aggregates only; no cookies; the IP is used in memory for the visitor count and dropped. */
  app.post('/api/v1/hit', async (req, reply) => {
    if (optedOut(req.headers)) return reply.code(204).send();
    if (!hitLimit(ipOf(req))) return reply.code(429).send({ error: 'too_many_requests' });
    const hit = parseHit(req.body, req.headers, [...ownHosts, req.hostname]);
    if (!hit) return reply.code(400).send({ error: 'bad_request', detail: 'send { "path": "/page", "ref"?: "<document.referrer>", "lang"?: "en" }' });
    bump('pageview', hit.path);
    if (hit.referrer) bump('referrer', hit.referrer);
    if (hit.lang) bump('lang', hit.lang);
    if (hit.country) bump('country', hit.country);
    if (seenVisitor(req.ip, String(req.headers['user-agent'] ?? ''), utcDay(now()))) bump('visitor', 'all');
    return reply.code(204).send();
  });

  // ---- Owner dashboard ---------------------------------------------------------------------------------------------
  const noStore = (reply: FastifyReply) => reply.header('cache-control', 'no-store').header('x-robots-tag', 'noindex, nofollow');
  /** Checks the Bearer token; answers 404 when no admin token is configured, 429 after 5 failures per IP in 15 minutes. */
  const adminAuth = async (req: FastifyRequest, reply: FastifyReply) => {
    noStore(reply);
    if (!adminHash) return reply.code(404).send({ error: 'not_found' });
    const ip = ipOf(req);
    const t = Date.now() / 1000;
    const f = adminFailures.get(ip);
    if (f && f.until > t && f.n >= 5) return reply.code(429).send({ error: 'too_many_requests' });
    const m = /^Bearer\s+(.+)$/i.exec(String(req.headers.authorization ?? ''));
    const given = createHash('sha256').update(m ? m[1]!.trim() : '').digest();
    if (m && timingSafeEqual(given, adminHash)) return;
    if (!f || f.until <= t) adminFailures.set(ip, { n: 1, until: t + 900 }); else f.n++;
    if (adminFailures.size > 10_000) for (const [k, v] of adminFailures) if (v.until <= t) adminFailures.delete(k);
    return reply.code(401).send({ error: 'unauthorized' });
  };

  app.get('/admin', async (_req, reply) => {
    noStore(reply);
    if (!adminHash) return reply.code(404).send({ error: 'not_found' });
    return reply.header('content-security-policy', ADMIN_CSP).header('referrer-policy', 'no-referrer').type('text/html; charset=utf-8').send(ADMIN_PAGE);
  });

  app.get<{ Querystring: { days?: string } }>('/api/v1/admin/stats', { preHandler: adminAuth }, async (req) => {
    const days = Math.min(Math.max(Math.floor(Number(req.query.days ?? 30)) || 30, 1), 365);
    const t = now();
    const dayList = Array.from({ length: days }, (_, i) => utcDay(t - (days - 1 - i) * 86400));
    const [rows, ov] = await Promise.all([o.store.stats(dayList[0]!), o.store.adminOverview(t)]);
    const series: Record<string, { day: string; count: number }[]> = {};
    const byKey: Record<string, Map<string, number>> = {};
    const perDay: Record<string, Map<string, number>> = {};
    for (const m of USAGE_METRICS) perDay[m] = new Map();
    for (const r of rows as StatRow[]) {
      (perDay[r.metric] ??= new Map()).set(r.day, (perDay[r.metric]!.get(r.day) ?? 0) + r.count);
      (byKey[r.metric] ??= new Map()).set(r.key, (byKey[r.metric]!.get(r.key) ?? 0) + r.count);
    }
    for (const [m, map] of Object.entries(perDay)) series[m] = dayList.map((day) => ({ day, count: map.get(day) ?? 0 }));
    const sorted = (m: string, limit = 50) => [...(byKey[m] ?? new Map<string, number>())].map(([key, count]) => ({ key, count }))
      .sort((a, b) => b.count - a.count || a.key.localeCompare(b.key)).slice(0, limit);
    const breakdown: Record<string, { key: string; count: number }[]> = {};
    for (const m of Object.keys(byKey)) breakdown[m] = sorted(m);
    const sum = (m: string) => (series[m] ?? []).reduce((a, p) => a + p.count, 0);
    return {
      days, from: dayList[0], to: dayList[dayList.length - 1], generated_at: t,
      totals: {
        cards: { total: ov.cardsTotal, revoked: ov.cardsRevoked, by_level: ov.cardsByLevel },
        active_intents: ov.activeIntents, codes_looked_up: sum('code_lookup'), reports_total: ov.reportsTotal,
        visitors: sum('visitor'), pageviews: sum('pageview'),
      },
      series, breakdown,
      top: { pages: sorted('pageview', 10), referrers: sorted('referrer', 10), languages: sorted('lang', 10), countries: sorted('country', 10), operator_domains: ov.topDomains.slice(0, 10) },
      newest_cards: ov.newestCards, newest_reports: ov.newestReports,
    };
  });

  app.get('/api/v1/admin/recent', { preHandler: adminAuth }, async () => {
    const ov = await o.store.adminOverview(now());
    return { cards: ov.newestCards, reports: ov.newestReports };
  });

  app.setNotFoundHandler((_req, reply) => reply.code(404).send({ error: 'not_found' }));
  return app;
}
