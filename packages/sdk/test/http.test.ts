import { describe, expect, it } from 'vitest';
import {
  avowHeaders,
  cardKeyResolver,
  createEnvelope,
  createIntent,
  decode,
  isFetchableDomain,
  readAvowHeaders,
  verifyHttpRequest,
  wellKnownCardResolver,
  wellKnownResolver,
  wellKnownRevocations,
  type CardPayload,
} from '../src/index.js';
import { IDS, NOW, world } from './helpers.js';

describe('HTTP binding', () => {
  it('writes and reads the Avow headers (grant chain comma-separated)', () => {
    const h = avowHeaders({ envelope: 'e.e.e', intent: 'i.i.i', grants: ['g1.g.g', 'g2.g.g'] });
    expect(h).toEqual({ 'Avow-Envelope': 'e.e.e', 'Avow-Intent': 'i.i.i', 'Avow-Grant': 'g1.g.g,g2.g.g' });
    expect(readAvowHeaders(new Headers(h))).toEqual({ envelope: 'e.e.e', intent: 'i.i.i', grants: ['g1.g.g', 'g2.g.g'] });
    // Node/Express style: lowercase names, repeated headers as arrays.
    expect(readAvowHeaders({ 'avow-envelope': 'e.e.e', 'avow-grant': ['g1.g.g', 'g2.g.g'] })).toEqual({ envelope: 'e.e.e', grants: ['g1.g.g', 'g2.g.g'] });
  });

  async function request() {
    const w = await world();
    const body = JSON.stringify({ slot: '10:30' });
    const intent = await createIntent({ iat: NOW, to: { type: 'avow', value: IDS.receiver }, purpose: 'appointment', channel: 'https' }, w.agent);
    const envelope = await createEnvelope({ to: { type: 'avow', value: IDS.receiver }, intent, grant: w.rootGrant, action: 'booking.request', body, iat: NOW }, w.agent);
    return { w, body, headers: avowHeaders({ envelope, intent, grants: [w.rootGrant] }) };
  }

  it('verifies a request with a known card', async () => {
    const { w, body, headers } = await request();
    const resolveKey = cardKeyResolver(decode<CardPayload>(w.card).payload, w.resolveKey);
    const r = await verifyHttpRequest({ headers, body, card: w.card, resolveKey, now: NOW });
    expect(r.ok, r.reason).toBe(true);
  });

  it('fetches the card and keys from .well-known when not given', async () => {
    const { w, body, headers } = await request();
    const urls: string[] = [];
    const fakeFetch = (async (url: string) => {
      urls.push(url);
      if (url === 'https://ops.example/.well-known/avow/jwks.json') return Response.json({ keys: [w.operator.publicJwk] });
      if (url === 'https://clinic.example/.well-known/avow/jwks.json') return Response.json({ keys: [w.principal.publicJwk] });
      if (url === 'https://ops.example/.well-known/avow/agents/mira.jwt') return new Response(w.card);
      return new Response('not found', { status: 404 });
    }) as typeof fetch;
    const resolveKey = wellKnownResolver(fakeFetch);
    const { wellKnownCardResolver } = await import('../src/index.js');
    const r = await verifyHttpRequest({ headers, body, resolveKey, resolveCard: wellKnownCardResolver(fakeFetch), now: NOW });
    expect(r.ok, r.reason).toBe(true);
    // The JWK set is cached: one fetch per domain.
    expect(urls.filter((u) => u.endsWith('ops.example/.well-known/avow/jwks.json'))).toHaveLength(1);
  });

  it('answers 401 for missing headers', async () => {
    const r = await verifyHttpRequest({ headers: {}, resolveKey: async () => null });
    expect(r).toMatchObject({ ok: false, status: 401, code: 'missing_header' });
    expect(r.reason).toContain('Avow-Envelope');
  });
});

describe('wellKnownResolver', () => {
  it('reports fetch failures clearly', async () => {
    const resolveKey = wellKnownResolver((async () => new Response('', { status: 500 })) as unknown as typeof fetch);
    await expect(resolveKey('avow:down.example:org:x', 'kid')).rejects.toMatchObject({ code: 'key_fetch_failed' });
  });
  it('never fetches from IP literals, local names or through redirects', async () => {
    const seen: [string, RequestInit | undefined][] = [];
    const spy = (async (url: string, init?: RequestInit) => { seen.push([url, init]); return Response.json({ keys: [] }); }) as unknown as typeof fetch;
    for (const id of ['avow:169.254.169.254:org:x', 'avow:localhost:org:x', 'avow:db.internal:org:x', 'avow:0x7f.1:org:x', 'avow:printer.local:agent:x']) {
      await expect(wellKnownResolver(spy)(id, 'kid')).rejects.toMatchObject({ code: 'key_fetch_failed' });
      await expect(wellKnownCardResolver(spy)(id)).rejects.toMatchObject({ code: 'key_fetch_failed' });
      await expect(wellKnownRevocations(spy)(id, 'j')).rejects.toMatchObject({ code: 'key_fetch_failed' });
    }
    expect(seen).toEqual([]);
    await wellKnownResolver(spy, { agentCards: false })('avow:voiceops.example:org:x', 'kid');
    expect(seen[0]![1]).toMatchObject({ redirect: 'error' });
    expect(isFetchableDomain('voiceops.example')).toBe(true);
    // Local development keeps working through an explicit URL override (§3.1).
    await wellKnownResolver(spy, { agentCards: false, urlFor: () => 'http://localhost:8080/jwks.json' })('avow:localhost:org:x', 'kid');
  });
  it('returns null for invalid Avow IDs', async () => {
    const resolveKey = wellKnownResolver((async () => Response.json({ keys: [] })) as unknown as typeof fetch);
    expect(await resolveKey('not-an-id', 'kid')).toBeNull();
  });
});
