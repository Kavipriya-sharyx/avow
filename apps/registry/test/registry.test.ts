import { createHash, randomUUID } from 'node:crypto';
import { CompactSign, importJWK } from 'jose';
import { describe, expect, it } from 'vitest';
import { createCard, createIntent, createReceipt, generateKeyPair, staticResolver } from '@avowprotocol/sdk';
import { buildRegistry, maskNumber } from '../src/app.js';
import { memoryStore } from '../src/store.js';

const now = () => Math.floor(Date.now() / 1000);

async function setup(revoked: { jti: string }[] = [], extra: { adminTokenSha256?: string; verifyUrl?: string } = {}) {
  const opKeys = await generateKeyPair();
  const agentKeys = await generateKeyPair();
  const operator = { ...opKeys, iss: 'avow:voiceops.example:org:voiceops' };
  const agent = { ...agentKeys, iss: 'avow:voiceops.example:agent:mira' };
  const store = memoryStore();
  const app = buildRegistry({
    store, publicUrl: 'https://avowprotocol.dev', salt: 'test-salt-0123456789-0123456789-xx',
    resolveKey: staticResolver({ 'voiceops.example': { keys: [opKeys.publicJwk] } }),
    fetchRevocations: async () => revoked,
    corsOrigins: ['https://avowprotocol.dev'], ...extra,
  });
  const card = await createCard({
    sub: agent.iss, kind: 'agent', name: 'Mira',
    operator: { id: operator.iss, name: 'VoiceOps' }, principal: { id: 'avow:northwind.example:org:northwind-clinic', name: 'Northwind Clinic' },
    ai: true, channels: [{ type: 'voice', numbers: ['+447700900001'] }, { type: 'whatsapp', numbers: ['+447700900002'] }],
    purposes: ['appointment'], max_scopes: ['message.send'], keys: { keys: [agentKeys.publicJwk] },
    display: 'Mira is an AI assistant run by VoiceOps for Northwind Clinic.',
  }, operator);
  const intent = (over: Record<string, unknown> = {}) => createIntent({
    to: { type: 'tel', value: '+447700900123' }, purpose: 'appointment', purpose_text: 'Confirming your appointment on Friday.',
    on_behalf_of: 'avow:northwind.example:org:northwind-clinic', basis: 'contract', channel: 'voice', ref: 'appt-1', exp: now() + 3600, ...over,
  }, agent);
  return { app, store, card, intent, agent, operator, opKeys, agentKeys };
}

const post = (app: any, url: string, payload: unknown) => app.inject({ method: 'POST', url, payload });

describe('Avow registry', () => {
  it('answers the demo code 000000 with a fixed, labelled, fictional result that cannot be reported', async () => {
    const { app, store } = await setup();
    for (const code of ['000000', '000 000', '000-000']) {
      const r = await app.inject({ url: `/api/v1/verify/code/${encodeURIComponent(code)}` });
      expect(r.statusCode).toBe(200);
      const d = r.json();
      expect(d).toMatchObject({ status: 'valid', demo: true, agent: { name: 'Mira (demo)', operator: { name: 'Northwind Clinic (demo)' }, level: 'L0' } });
      expect(d.intent.expires_at).toBeGreaterThan(now());
      expect(d.intent.to_hint).toBe('+4477•••••456');
    }
    expect(await store.getIntentByCode('000000', now())).toBeNull();
    const rep = await post(app, '/api/v1/reports', { target: '000 000', reason: 'scam' });
    expect(rep.statusCode).toBe(400);
    expect(rep.json().error).toBe('demo_code');
    expect(await store.countReports('code:000000')).toBe(0);
  });

  it('registers a domain-verified card (L1), finds it by number, refuses another operator taking the ID', async () => {
    const { app, card } = await setup();
    const r = await post(app, '/api/v1/cards', { jws: card });
    expect(r.statusCode).toBe(201);
    expect(r.json()).toMatchObject({ id: 'avow:voiceops.example:agent:mira', level: 'L1', numbers: ['+447700900001', '+447700900002'] });
    const found = await app.inject({ url: '/api/v1/agents?number=%2B447700900002' });
    expect(found.json().agents.map((a: any) => a.name)).toEqual(['Mira']);
    expect(found.json().agents[0]).not.toHaveProperty('keys');
    expect((await app.inject({ url: '/api/v1/agents' })).statusCode).toBe(400);
    expect((await app.inject({ url: `/api/v1/cards/${encodeURIComponent('avow:voiceops.example:agent:mira')}` })).json().agent.level).toBe('L1');
  });

  it('a card whose key is not on the domain needs self-supplied keys and is only L0', async () => {
    const other = await generateKeyPair();
    const { app } = await setup();
    const signer = { ...other, iss: 'avow:unknown.example:org:x' };
    const card = await createCard({ sub: 'avow:unknown.example:agent:bot', kind: 'agent', name: 'Bot', operator: { id: signer.iss, name: 'X' }, ai: true, purposes: ['support'], max_scopes: ['message.send'] }, signer);
    expect((await post(app, '/api/v1/cards', { jws: card })).statusCode).toBe(401);
    const r = await post(app, '/api/v1/cards', { jws: card, jwks: { keys: [other.publicJwk] } });
    expect(r.json()).toMatchObject({ level: 'L0' });
  });

  it('only the key that registered an L0 card can update it; the domain owner can always take it over', async () => {
    const owner = await generateKeyPair();
    const attacker = await generateKeyPair();
    const { app, card: domainCard } = await setup();
    const id = 'avow:voiceops.example:agent:mira';
    const cardBy = (k: typeof owner, name: string) => createCard({ sub: id, kind: 'agent', name, operator: { id: 'avow:voiceops.example:org:voiceops', name }, ai: true, purposes: ['appointment'], max_scopes: ['message.send'] }, { ...k, iss: 'avow:voiceops.example:org:voiceops' });
    const reg = async (k: typeof owner, name: string, jwk = k.publicJwk) => post(app, '/api/v1/cards', { jws: await cardBy(k, name), jwks: { keys: [jwk] } });

    expect((await reg(owner, 'Original')).statusCode).toBe(201);
    expect((await reg(owner, 'Original v2')).statusCode).toBe(200);
    // A different key is refused, even when it is labelled with the owner's kid.
    const hijack = await reg(attacker, 'Hijacker');
    expect(hijack.statusCode).toBe(409);
    expect(hijack.json().error).toBe('key_mismatch');
    const relabelled = { ...attacker, kid: owner.kid, publicJwk: { ...attacker.publicJwk, kid: owner.kid }, privateJwk: { ...attacker.privateJwk, kid: owner.kid } };
    expect((await reg(relabelled, 'Hijacker', relabelled.publicJwk)).statusCode).toBe(409);
    expect((await app.inject({ url: `/api/v1/cards/${encodeURIComponent(id)}` })).json().agent.name).toBe('Original v2');
    // The real domain owner (key on the domain) takes it over at L1.
    const take = await post(app, '/api/v1/cards', { jws: domainCard });
    expect(take.statusCode).toBe(200);
    expect(take.json().level).toBe('L1');
  });

  it('an intent gets a 6-digit code; the verify page shows who, why and for whom, never the full number', async () => {
    const { app, card, intent } = await setup();
    await post(app, '/api/v1/cards', { jws: card });
    const r = await post(app, '/api/v1/intents', { jws: await intent() });
    expect(r.statusCode).toBe(201);
    const { code, spoken, verify_url } = r.json();
    expect(code).toMatch(/^\d{6}$/);
    expect(spoken).toBe(`${code.slice(0, 3)} ${code.slice(3)}`);
    expect(verify_url).toBe(`https://avowprotocol.dev/v/${code}`);
    const v = await app.inject({ url: `/api/v1/verify/code/${code}` });
    expect(v.json()).toMatchObject({ status: 'valid', agent: { name: 'Mira', ai: true, level: 'L1', principal: { name: 'Northwind Clinic' } }, intent: { purpose: 'appointment', to_hint: maskNumber('+447700900123') } });
    expect(v.body).not.toContain('7700900123');
    expect(v.body).not.toContain('+447700900123');
    // Locally the website runs on its own port: verify links can point there.
    const local = await setup([], { verifyUrl: 'http://localhost:4321' });
    await post(local.app, '/api/v1/cards', { jws: local.card });
    expect((await post(local.app, '/api/v1/intents', { jws: await local.intent() })).json().verify_url).toMatch(/^http:\/\/localhost:4321\/v\/\d{6}$/);
    // Unknown and malformed codes.
    expect((await app.inject({ url: '/api/v1/verify/code/100000' })).json().status).toBe('unknown');
    expect((await app.inject({ url: '/api/v1/verify/code/12' })).statusCode).toBe(400);
  });

  it('refuses intents from unregistered agents, with a purpose the card does not allow, or lasting too long', async () => {
    const { app, card, intent } = await setup();
    expect((await post(app, '/api/v1/intents', { jws: await intent() })).statusCode).toBe(404);
    await post(app, '/api/v1/cards', { jws: card });
    expect((await post(app, '/api/v1/intents', { jws: await intent({ purpose: 'sales_cold' }) })).statusCode).toBe(403);
    expect((await post(app, '/api/v1/intents', { jws: await intent({ exp: now() + 30 * 86400 }) })).statusCode).toBe(400);
  });

  it('accepts avow/0.2 objects, avow/0.1 objects and the political purpose like any other purpose', async () => {
    const { app, agent, operator, agentKeys } = await setup();
    const card = await createCard({
      sub: agent.iss, kind: 'agent', name: 'Mira', operator: { id: operator.iss, name: 'VoiceOps' },
      ai: true, purposes: ['political', 'survey'], max_scopes: ['message.send'], keys: { keys: [agentKeys.publicJwk] },
    }, operator);
    expect(JSON.parse(Buffer.from(card.split('.')[1]!, 'base64url').toString()).v).toBe('avow/0.2');
    expect((await post(app, '/api/v1/cards', { jws: card })).statusCode).toBe(201);
    const political = await createIntent({
      to: { type: 'tel', value: '+447700900123' }, purpose: 'political', purpose_text: 'Asking whether you plan to vote on Thursday.',
      channel: 'voice', ref: 'campaign-1', exp: now() + 3600,
    }, agent);
    const r = await post(app, '/api/v1/intents', { jws: political });
    expect(r.statusCode).toBe(201);
    expect((await app.inject({ url: `/api/v1/verify/code/${r.json().code}` })).json().intent.purpose).toBe('political');
    const old = await createIntent({ v: 'avow/0.1', to: { type: 'tel', value: '+447700900124' }, purpose: 'survey', ref: 'survey-1', exp: now() + 3600 }, agent);
    expect((await post(app, '/api/v1/intents', { jws: old })).statusCode).toBe(201);
    expect((await app.inject({ url: '/health' })).json().accepts).toEqual(['avow/0.1', 'avow/0.2']);
  });

  it('the same intent twice returns the same code', async () => {
    const { app, card, intent } = await setup();
    await post(app, '/api/v1/cards', { jws: card });
    const jws = await intent();
    const a = (await post(app, '/api/v1/intents', { jws })).json().code;
    const b = (await post(app, '/api/v1/intents', { jws })).json().code;
    expect(a).toBe(b);
  });

  it('revocations from the operator domain mark the card, and its codes show as revoked', async () => {
    const list: { jti: string }[] = [];
    const { app, card, intent } = await setup(list);
    await post(app, '/api/v1/cards', { jws: card });
    const { code } = (await post(app, '/api/v1/intents', { jws: await intent() })).json();
    expect((await app.inject({ url: `/api/v1/verify/code/${code}` })).json().status).toBe('valid');
    list.push({ jti: JSON.parse(Buffer.from(card.split('.')[1]!, 'base64url').toString()).jti });
    expect((await post(app, '/api/v1/revocations/sync', { domain: 'voiceops.example' })).json()).toMatchObject({ revoked: 1, cards_revoked: 1 });
    const v = (await app.inject({ url: `/api/v1/verify/code/${code}` })).json();
    expect(v).toMatchObject({ status: 'revoked', agent: { revoked: true } });
    // A revoked agent cannot register new intents.
    expect((await post(app, '/api/v1/intents', { jws: await intent({ ref: 'appt-2' }) })).statusCode).toBe(403);
  });

  it('ignores a revocation another domain publishes for this operator\'s jti', async () => {
    const list: { jti: string }[] = [];
    const { app, card, intent } = await setup(list); // fetchRevocations serves this list for whatever domain is asked
    await post(app, '/api/v1/cards', { jws: card });
    const { code } = (await post(app, '/api/v1/intents', { jws: await intent() })).json();
    list.push({ jti: JSON.parse(Buffer.from(card.split('.')[1]!, 'base64url').toString()).jti });
    expect((await post(app, '/api/v1/revocations/sync', { domain: 'attacker.example' })).json()).toMatchObject({ cards_revoked: 0 });
    expect((await app.inject({ url: `/api/v1/verify/code/${code}` })).json()).toMatchObject({ status: 'valid', agent: { revoked: false } });
    expect((await post(app, '/api/v1/cards', { jws: card })).statusCode).toBe(200);
    expect((await post(app, '/api/v1/intents', { jws: await intent({ ref: 'appt-2' }) })).statusCode).toBe(201);
  });

  it('explains any object, and records log heads that only move forward', async () => {
    const { app, card, agent } = await setup();
    await post(app, '/api/v1/cards', { jws: card });
    const e = await post(app, '/api/v1/verify', { jws: card });
    expect(e.json()).toMatchObject({ valid: true, typ: 'avow-card+jwt', issuer: 'avow:voiceops.example:org:voiceops' });
    expect((await post(app, '/api/v1/verify', { jws: 'not.a.jws' })).json().valid).toBe(false);
    const r1 = await createReceipt({ log: agent.iss, action: 'message.send', outcome: 'done' }, agent);
    const r2 = await createReceipt({ log: agent.iss, action: 'message.send', outcome: 'done' }, agent, r1);
    expect((await post(app, '/api/v1/log-heads', { jws: r2 })).statusCode).toBe(201);
    expect((await post(app, '/api/v1/log-heads', { jws: r1 })).statusCode).toBe(409);
    const chk = await post(app, '/api/v1/receipts/check', { receipts: [r1, r2] });
    expect(chk.json()).toMatchObject({ ok: true, matches_published_head: true });
  });

  it('takes reports against a code or an agent, and counts them on the agent', async () => {
    const { app, card, intent } = await setup();
    await post(app, '/api/v1/cards', { jws: card });
    const { code } = (await post(app, '/api/v1/intents', { jws: await intent() })).json();
    expect((await post(app, '/api/v1/reports', { target: code, reason: 'ignored_opt_out' })).statusCode).toBe(201);
    expect((await post(app, '/api/v1/reports', { target: code, reason: 'because' })).statusCode).toBe(400);
    expect((await app.inject({ url: `/api/v1/verify/code/${code}` })).json().reports).toBe(1);
  });

  it('takes reports against unknown codes as possible fakes, never linked to an agent', async () => {
    const { app, card } = await setup();
    await post(app, '/api/v1/cards', { jws: card });
    const r = await post(app, '/api/v1/reports', { target: '000 111', reason: 'scam', from: '+91 98765 43210', detail: 'said it was my bank' });
    expect(r.statusCode).toBe(201);
    expect(r.json()).toMatchObject({ ok: true, fake_code: true });
    expect((await post(app, '/api/v1/reports', { target: '000111', reason: 'scam', from: 'call me' })).statusCode).toBe(400);
    expect((await post(app, '/api/v1/reports', { target: 'avow:nobody.example:agent:x', reason: 'scam' })).statusCode).toBe(404);
  });

  it('answers browsers only from allowed origins', async () => {
    const { app } = await setup();
    const ok = await app.inject({ url: '/health', headers: { origin: 'https://avowprotocol.dev' } });
    expect(ok.headers['access-control-allow-origin']).toBe('https://avowprotocol.dev');
    const no = await app.inject({ url: '/health', headers: { origin: 'https://evil.example' } });
    expect(no.headers['access-control-allow-origin']).toBeUndefined();
  });
});

const ADMIN_TOKEN = 'example-admin-token-not-a-real-secret';
const adminHash = createHash('sha256').update(ADMIN_TOKEN).digest('hex');
const today = () => new Date().toISOString().slice(0, 10);
const hit = (app: any, payload: unknown, headers: Record<string, string> = {}) =>
  app.inject({ method: 'POST', url: '/api/v1/hit', payload, headers: { 'user-agent': 'TestBrowser/1.0', ...headers } });

describe('analytics and owner dashboard', () => {
  it('aggregates hits per day: path without query, referrer host only (own host dropped), language, country, unique visitors', async () => {
    const { app, store } = await setup();
    expect((await hit(app, { path: '/docs?token=abc', ref: 'https://www.news.example/story/1?x=1', lang: 'en-GB' }, { 'cf-ipcountry': 'gb' })).statusCode).toBe(204);
    expect((await hit(app, { path: '/docs', ref: 'https://avowprotocol.dev/' })).statusCode).toBe(204);
    // sendBeacon posts text/plain
    expect((await app.inject({ method: 'POST', url: '/api/v1/hit', payload: JSON.stringify({ path: '/' }), headers: { 'content-type': 'text/plain', 'user-agent': 'Other/2.0' } })).statusCode).toBe(204);
    expect((await hit(app, { path: 'no-slash' })).statusCode).toBe(400);
    expect((await hit(app, { path: `/${'a'.repeat(250)}` })).statusCode).toBe(400);
    const rows = await store.stats(today());
    const get = (metric: string, key: string) => rows.find((r) => r.metric === metric && r.key === key)?.count;
    expect(get('pageview', '/docs')).toBe(2);
    expect(get('pageview', '/')).toBe(1);
    expect(get('referrer', 'news.example')).toBe(1);
    expect(rows.filter((r) => r.metric === 'referrer')).toHaveLength(1);
    expect(get('lang', 'en')).toBe(1);
    expect(get('country', 'GB')).toBe(1);
    expect(get('visitor', 'all')).toBe(2); // same IP + UA twice counts once; another UA counts again
    expect(JSON.stringify(rows)).not.toContain('token=abc');
    expect(JSON.stringify(rows)).not.toContain('127.0.0.1');
  });

  it('counts nothing when the browser sends Do Not Track or Global Privacy Control', async () => {
    const { app, store } = await setup();
    expect((await hit(app, { path: '/' }, { dnt: '1' })).statusCode).toBe(204);
    expect((await hit(app, { path: '/' }, { 'sec-gpc': '1' })).statusCode).toBe(204);
    expect(await store.stats('2000-01-01')).toEqual([]);
  });

  it('admin page and API answer 404 when no admin token is configured', async () => {
    const { app } = await setup();
    expect((await app.inject({ url: '/admin' })).statusCode).toBe(404);
    const r = await app.inject({ url: '/api/v1/admin/stats', headers: { authorization: `Bearer ${ADMIN_TOKEN}` } });
    expect(r.statusCode).toBe(404);
    expect((await app.inject({ url: '/api/v1/admin/recent' })).statusCode).toBe(404);
  });

  it('refuses a bad token with 401, and with 429 after 5 failures', async () => {
    const { app } = await setup([], { adminTokenSha256: adminHash });
    const bad = await app.inject({ url: '/api/v1/admin/stats', headers: { authorization: 'Bearer wrong' } });
    expect(bad.statusCode).toBe(401);
    expect(bad.headers['cache-control']).toBe('no-store');
    expect((await app.inject({ url: '/api/v1/admin/recent' })).statusCode).toBe(401);
    for (let i = 0; i < 3; i++) await app.inject({ url: '/api/v1/admin/stats', headers: { authorization: 'Bearer wrong' } });
    expect((await app.inject({ url: '/api/v1/admin/stats', headers: { authorization: `Bearer ${ADMIN_TOKEN}` } })).statusCode).toBe(429);
  });

  it('serves the dashboard page with noindex, no-store and a strict CSP', async () => {
    const { app } = await setup([], { adminTokenSha256: adminHash });
    const r = await app.inject({ url: '/admin' });
    expect(r.statusCode).toBe(200);
    expect(r.headers['content-type']).toContain('text/html');
    expect(r.headers['x-robots-tag']).toContain('noindex');
    expect(r.headers['cache-control']).toBe('no-store');
    expect(r.headers['content-security-policy']).toContain("default-src 'none'");
    expect(r.body).not.toMatch(/<script[^>]+src=/);
  });

  it('counts cards, intents and code lookups, and returns the dashboard data with a good token', async () => {
    const { app, card, intent } = await setup([], { adminTokenSha256: adminHash });
    await post(app, '/api/v1/cards', { jws: card });
    const { code } = (await post(app, '/api/v1/intents', { jws: await intent() })).json();
    await app.inject({ url: `/api/v1/verify/code/${code}` });
    await app.inject({ url: '/api/v1/verify/code/100000' });
    await post(app, '/api/v1/reports', { target: code, reason: 'scam', detail: 'called me from +447700900999' });
    await post(app, '/api/v1/verify', { jws: card });
    await hit(app, { path: '/' });
    const r = await app.inject({ url: '/api/v1/admin/stats?days=7', headers: { authorization: `Bearer ${ADMIN_TOKEN}` } });
    expect(r.statusCode).toBe(200);
    expect(r.headers['x-robots-tag']).toContain('noindex');
    const d = r.json();
    expect(d.days).toBe(7);
    expect(d.to).toBe(today());
    expect(d.totals).toMatchObject({ cards: { total: 1, revoked: 0, by_level: { L0: 0, L1: 1, L2: 0, L3: 0 } }, active_intents: 1, codes_looked_up: 2, reports_total: 1, visitors: 1, pageviews: 1 });
    expect(d.series.card_registered).toHaveLength(7);
    expect(d.series.card_registered.at(-1)).toEqual({ day: today(), count: 1 });
    expect(d.series.intent_registered.at(-1).count).toBe(1);
    expect(d.breakdown.card_registered).toEqual([{ key: 'L1', count: 1 }]);
    expect(d.breakdown.intent_registered).toEqual([{ key: 'appointment', count: 1 }]);
    expect(d.breakdown.code_lookup).toEqual([{ key: 'unknown', count: 1 }, { key: 'valid', count: 1 }]);
    expect(d.breakdown.report).toEqual([{ key: 'scam', count: 1 }]);
    expect(d.breakdown.verify_api).toEqual([{ key: 'avow-card+jwt', count: 1 }]);
    expect(d.top.pages).toEqual([{ key: '/', count: 1 }]);
    expect(d.top.operator_domains).toEqual([{ key: 'voiceops.example', count: 1 }]);
    expect(d.newest_cards[0]).toMatchObject({ id: 'avow:voiceops.example:agent:mira', name: 'Mira', operator: 'voiceops.example', level: 'L1' });
    expect(d.newest_reports[0]).toMatchObject({ reason: 'scam', target: 'avow:voiceops.example:agent:mira' });
    // No reporter data, no numbers.
    expect(r.body).not.toContain('ipHash');
    expect(r.body).not.toContain('7700900');
    const recent = await app.inject({ url: '/api/v1/admin/recent', headers: { authorization: `Bearer ${ADMIN_TOKEN}` } });
    expect(recent.json()).toMatchObject({ cards: [{ name: 'Mira' }], reports: [{ reason: 'scam' }] });
  });

  it('a failing statistics store never breaks the main request', async () => {
    const { app, store, card } = await setup();
    store.bump = async () => { throw new Error('stats down'); };
    expect((await post(app, '/api/v1/cards', { jws: card })).statusCode).toBe(201);
    expect((await hit(app, { path: '/' })).statusCode).toBe(204);
  });
});

describe('code history (private to the agent)', () => {
  const signRequest = async (signer: { privateJwk: any; kid: string; iss: string }, over: Record<string, unknown> = {}, typ = 'avow-request+jwt') => {
    const t = now();
    const payload = { iss: signer.iss, aud: 'https://avowprotocol.dev', iat: t, exp: t + 120, jti: randomUUID(), ...over };
    return new CompactSign(new TextEncoder().encode(JSON.stringify(payload)))
      .setProtectedHeader({ alg: 'EdDSA', typ, kid: signer.kid, iss: signer.iss })
      .sign(await importJWK(signer.privateJwk, 'EdDSA'));
  };
  const history = (app: any, jws?: string, q = '') => app.inject({ url: `/api/v1/codes${q}`, headers: jws ? { authorization: `Avow ${jws}` } : {} });

  it('lists the agent\'s codes with status, times, lookups and reports', async () => {
    const { app, card, intent, agent } = await setup();
    await post(app, '/api/v1/cards', { jws: card });
    const a = (await post(app, '/api/v1/intents', { jws: await intent({ ref: 'a', exp: now() + 1800 }) })).json().code;
    const b = (await post(app, '/api/v1/intents', { jws: await intent({ ref: 'b', exp: now() + 600 }) })).json().code;
    await app.inject({ url: `/api/v1/verify/code/${a}` });
    await app.inject({ url: `/api/v1/verify/code/${a}` });
    await post(app, '/api/v1/reports', { target: a, reason: 'scam' });
    const r = await history(app, await signRequest(agent));
    expect(r.statusCode).toBe(200);
    const d = r.json();
    expect(d.agent).toMatchObject({ id: agent.iss, name: 'Mira', revoked: false });
    expect(d.codes).toHaveLength(2);
    const byCode = Object.fromEntries(d.codes.map((c: any) => [c.code, c]));
    expect(byCode[a]).toMatchObject({ status: 'valid', purpose: 'appointment', channel: 'voice', lookups: 2, reports: 1, to_hint: maskNumber('+447700900123') });
    expect(byCode[b]).toMatchObject({ status: 'valid', lookups: 0, reports: 0 });
    expect(byCode[a].expires_at - byCode[a].created_at).toBeGreaterThan(1700);
    expect(r.body).not.toContain('7700900123');
    // paging
    const p1 = (await history(app, await signRequest(agent), '?limit=1')).json();
    expect(p1.codes).toHaveLength(1);
    expect(p1.next_before).toBeTypeOf('number');
  });

  it('refuses requests without a valid, fresh, single-use signature from the agent key', async () => {
    const { app, card, agent } = await setup();
    await post(app, '/api/v1/cards', { jws: card });
    expect((await history(app)).statusCode).toBe(401);
    const stranger = await generateKeyPair();
    const fake = await signRequest({ privateJwk: stranger.privateJwk, kid: agent.kid, iss: agent.iss });
    expect((await history(app, fake)).json().error).toBe('bad_signature');
    expect((await history(app, await signRequest(agent, {}, 'avow-intent+jwt'))).json().error).toBe('bad_typ');
    expect((await history(app, await signRequest(agent, { aud: 'https://evil.example' }))).json().error).toBe('bad_audience');
    expect((await history(app, await signRequest(agent, { iat: now() - 1000, exp: now() - 10 }))).json().error).toBe('expired');
    expect((await history(app, await signRequest(agent, { exp: now() + 3600 }))).json().error).toBe('bad_time');
    const once = await signRequest(agent);
    expect((await history(app, once)).statusCode).toBe(200);
    const again = await history(app, once);
    expect(again.statusCode).toBe(401);
    expect(again.json().error).toBe('replayed');
  });
});
