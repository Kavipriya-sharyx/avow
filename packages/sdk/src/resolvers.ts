import { TYP } from './constants.js';
import { AvowError } from './errors.js';
import { parseAvowId } from './ids.js';
import { findKey } from './keys.js';
import type { CardPayload, Jwk, JwkSet, KeyResolver } from './types.js';
import { verify } from './verify.js';

type FetchLike = typeof fetch;

const FETCH_TIMEOUT_MS = 10_000;
const MAX_FETCH_BYTES = 256 * 1024;

/**
 * True when `domain` (from an Avow ID) is a public DNS name the default resolvers may fetch from.
 * Refuses IP literals (WHATWG URL parsing treats a numeric or 0x-hex last label as IPv4), single-label
 * names such as `localhost`, and local-only suffixes, so a forged ID cannot point a verifier at its own network.
 * shortcut: a public name that resolves to a private IP still passes; pin DNS in the fetch layer if that matters.
 */
export function isFetchableDomain(domain: string): boolean {
  const labels = domain.toLowerCase().split('.');
  if (labels.length < 2) return false;
  if (/^(0x[0-9a-f]*|[0-9]+)$/.test(labels[labels.length - 1]!)) return false;
  return !/\.(localhost|local|internal|lan|home\.arpa)$/.test(domain.toLowerCase());
}

function assertFetchable(domain: string, customUrl: boolean): void {
  if (!customUrl && !isFetchableDomain(domain)) {
    throw new AvowError('key_fetch_failed', `refusing to fetch from ${domain}: not a public DNS name`);
  }
}

/** GET with no redirects (§3.2: keys come from the domain itself), a timeout and a size limit. */
async function safeGet(doFetch: FetchLike, url: string, headers?: Record<string, string>): Promise<Response> {
  const res = await doFetch(url, { ...(headers ? { headers } : {}), redirect: 'error', signal: AbortSignal.timeout(FETCH_TIMEOUT_MS) });
  // shortcut: trusts Content-Length; a chunked response is capped only after it is read (card text below).
  const len = Number(res.headers?.get?.('content-length') ?? 0);
  if (len > MAX_FETCH_BYTES) throw new Error(`response too large (${len} bytes)`);
  return res;
}

export interface WellKnownOptions {
  /** How long a fetched JWK set is reused. Default 300. */
  cacheSeconds?: number;
  /** Builds the JWKS URL for a domain; override for local testing. */
  urlFor?: (domain: string) => string;
  /**
   * For agent and machine signers whose key is not in the domain's JWK set,
   * fetch their Agent Card from /.well-known/avow/agents/<name>.jwt, verify it
   * with the operator's keys and use the keys it lists. Default true.
   */
  agentCards?: boolean;
  /** Builds the card URL; override for local testing. */
  cardUrlFor?: (domain: string, name: string) => string;
}

export const wellKnownJwksUrl = (domain: string) => `https://${domain}/.well-known/avow/jwks.json`;
export const wellKnownCardUrl = (domain: string, name: string) => `https://${domain}/.well-known/avow/agents/${name}.jwt`;

/**
 * Resolves keys from `https://<domain>/.well-known/avow/jwks.json`, where the
 * domain comes from the signer's Avow ID (§3.2). Results are cached; an
 * unknown kid triggers one refetch so rotated keys are picked up.
 */
export function wellKnownResolver(fetchImpl?: FetchLike, opts: WellKnownOptions = {}): KeyResolver {
  const doFetch = fetchImpl ?? globalThis.fetch.bind(globalThis);
  const ttl = (opts.cacheSeconds ?? 300) * 1000;
  const urlFor = opts.urlFor ?? wellKnownJwksUrl;
  const cache = new Map<string, { set: JwkSet; at: number }>();

  const load = async (domain: string): Promise<JwkSet> => {
    assertFetchable(domain, Boolean(opts.urlFor));
    const url = urlFor(domain);
    let res: Response;
    try {
      res = await safeGet(doFetch, url, { accept: 'application/json' });
    } catch (err) {
      throw new AvowError('key_fetch_failed', `could not fetch ${url}: ${(err as Error).message}`);
    }
    if (!res.ok) throw new AvowError('key_fetch_failed', `${url} answered HTTP ${res.status}`);
    let body: unknown;
    try {
      body = await res.json();
    } catch {
      throw new AvowError('key_fetch_failed', `${url} did not return JSON`);
    }
    if (!body || !Array.isArray((body as JwkSet).keys)) throw new AvowError('key_fetch_failed', `${url} is not a JWK set`);
    const set = body as JwkSet;
    cache.set(domain, { set, at: Date.now() });
    return set;
  };

  const fromDomain: KeyResolver = async (iss, kid) => {
    const id = parseAvowId(iss);
    if (!id) return null;
    const cached = cache.get(id.domain);
    if (cached && Date.now() - cached.at < ttl) {
      const key = await findKey(cached.set, kid);
      // Refetch on a miss, but not more than every 10 s, so bad kids cannot hammer the domain.
      if (key || Date.now() - cached.at < 10_000) return key;
    }
    return findKey(await load(id.domain), kid);
  };

  if (opts.agentCards === false) return fromDomain;
  const cards = wellKnownCardResolver(doFetch, opts.cardUrlFor ? { urlFor: opts.cardUrlFor } : {});
  const cardKeys = new Map<string, { keys: JwkSet | undefined; at: number }>();
  return async (iss, kid) => {
    const key = await fromDomain(iss, kid);
    const id = parseAvowId(iss);
    if (key || !id || (id.kind !== 'agent' && id.kind !== 'machine')) return key;
    let entry = cardKeys.get(iss);
    if (!entry || Date.now() - entry.at >= ttl) {
      const jws = await cards(iss);
      let keys: JwkSet | undefined;
      if (jws) {
        const { payload } = await verify(jws, { resolveKey: fromDomain, expectTyp: TYP.card });
        if (payload.sub !== iss) throw new AvowError('unknown_key', `the card published for ${iss} describes ${payload.sub}`);
        keys = payload.keys;
      }
      entry = { keys, at: Date.now() };
      cardKeys.set(iss, entry);
    }
    return findKey(entry.keys, kid);
  };
}

/** Resolves keys from a fixed map of Avow ID or domain → JWK set (tests, pinned keys, offline use). */
export function staticResolver(sets: Record<string, JwkSet | Jwk[]>): KeyResolver {
  return async (iss, kid) => {
    const domain = parseAvowId(iss)?.domain;
    for (const name of [iss, domain]) {
      if (!name) continue;
      const entry = sets[name];
      if (!entry) continue;
      const key = await findKey(Array.isArray(entry) ? { keys: entry } : entry, kid);
      if (key) return key;
    }
    return null;
  };
}

/**
 * Agent-signed objects use the keys listed in the agent's (already verified)
 * card (§3.3 step 2). Pass one card or several (for example every agent in a
 * delegation chain). Falls back to `fallback` for every other signer.
 */
export function cardKeyResolver(cards: CardPayload | CardPayload[], fallback?: KeyResolver): KeyResolver {
  const list = Array.isArray(cards) ? cards : [cards];
  return async (iss, kid) => {
    for (const card of list) {
      if (card.sub !== iss) continue;
      const key = await findKey(card.keys, kid);
      if (key) return key;
    }
    return fallback ? fallback(iss, kid) : null;
  };
}

/** Tries resolvers in order and returns the first key found. */
export function chainResolvers(...resolvers: KeyResolver[]): KeyResolver {
  return async (iss, kid) => {
    for (const r of resolvers) {
      const key = await r(iss, kid);
      if (key) return key;
    }
    return null;
  };
}

/** Finds an Agent Card JWS for an agent's Avow ID. */
export type CardResolver = (agentId: string) => Promise<string | null>;

/** Fetches cards from `https://<domain>/.well-known/avow/agents/<name>.jwt` (§4). */
export function wellKnownCardResolver(fetchImpl?: FetchLike, opts: { urlFor?: (domain: string, name: string) => string } = {}): CardResolver {
  const doFetch = fetchImpl ?? globalThis.fetch.bind(globalThis);
  const urlFor = opts.urlFor ?? wellKnownCardUrl;
  return async (agentId) => {
    const id = parseAvowId(agentId);
    if (!id) return null;
    assertFetchable(id.domain, Boolean(opts.urlFor));
    const url = urlFor(id.domain, id.name);
    let res: Response;
    try {
      res = await safeGet(doFetch, url);
    } catch (err) {
      throw new AvowError('key_fetch_failed', `could not fetch card ${url}: ${(err as Error).message}`);
    }
    if (res.status === 404) return null;
    if (!res.ok) throw new AvowError('key_fetch_failed', `${url} answered HTTP ${res.status}`);
    const text = await res.text();
    if (text.length > MAX_FETCH_BYTES) throw new AvowError('key_fetch_failed', `${url} is too large for an Agent Card`);
    return text.trim();
  };
}

/** Checks `https://<domain>/.well-known/avow/revoked.json` (§11), cached for `cacheSeconds` (default 600). */
export function wellKnownRevocations(fetchImpl?: FetchLike, opts: { cacheSeconds?: number; urlFor?: (domain: string) => string } = {}) {
  const doFetch = fetchImpl ?? globalThis.fetch.bind(globalThis);
  const ttl = (opts.cacheSeconds ?? 600) * 1000;
  const urlFor = opts.urlFor ?? ((d: string) => `https://${d}/.well-known/avow/revoked.json`);
  const cache = new Map<string, { jtis: Set<string>; at: number }>();
  return async (iss: string, jti: string): Promise<boolean> => {
    const domain = parseAvowId(iss)?.domain;
    if (!domain) return false;
    let entry = cache.get(domain);
    if (!entry || Date.now() - entry.at >= ttl) {
      assertFetchable(domain, Boolean(opts.urlFor));
      const res = await safeGet(doFetch, urlFor(domain), { accept: 'application/json' });
      const jtis = new Set<string>();
      if (res.ok) {
        const body = (await res.json()) as { revoked?: { jti?: unknown }[] };
        for (const r of body.revoked ?? []) if (typeof r.jti === 'string') jtis.add(r.jti);
      } else if (res.status !== 404) {
        throw new AvowError('key_fetch_failed', `${urlFor(domain)} answered HTTP ${res.status}`);
      }
      entry = { jtis, at: Date.now() };
      cache.set(domain, entry);
    }
    return entry.jtis.has(jti);
  };
}
