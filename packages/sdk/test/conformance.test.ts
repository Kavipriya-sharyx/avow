import { readFileSync, readdirSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';
import {
  canonicalJson,
  cardKeyResolver,
  checkAction,
  checkTool,
  contactAllowed,
  hash,
  limitsWidening,
  toolDescriptionHash,
  memoryReplayStore,
  scopeAllowed,
  scopeCovers,
  staticResolver,
  verify,
  verifyGrantChain,
  verifyReceiptChain,
  type CardPayload,
  type JwkSet,
  type KeyResolver,
} from '../src/index.js';

const dir = join(import.meta.dirname, '..', '..', '..', 'conformance');
const load = (name: string) => JSON.parse(readFileSync(join(dir, 'vectors', name), 'utf8'));

// What https://<domain>/.well-known/avow/jwks.json serves, for each test domain.
const domains: Record<string, JwkSet> = {};
for (const file of readdirSync(join(dir, 'keys', 'jwks'))) {
  domains[file.replace(/\.json$/, '')] = JSON.parse(readFileSync(join(dir, 'keys', 'jwks', file), 'utf8'));
}
const domainResolver = staticResolver(domains);

/** Domain keys for orgs, card keys for agents (the cards are verified first). */
async function resolverFor(file: { now: number; cards: string[] }): Promise<KeyResolver> {
  const cards: CardPayload[] = [];
  for (const jws of file.cards) cards.push((await verify(jws, { resolveKey: domainResolver, now: file.now, expectTyp: 'avow-card+jwt' })).payload);
  return cardKeyResolver(cards, domainResolver);
}

describe('conformance: verify.json', async () => {
  const file = load('verify.json');
  const resolveKey = await resolverFor(file);
  for (const v of file.vectors) {
    it(`${v.id}: ${v.description}`, async () => {
      const run = verify(v.jws, { resolveKey, now: v.now, ...(v.expect_typ ? { expectTyp: v.expect_typ } : {}) });
      if (v.expect.valid) await expect(run).resolves.toBeTruthy();
      else await expect(run).rejects.toMatchObject({ code: v.expect.error });
    });
  }
});

describe('conformance: grant-chains.json', async () => {
  const file = load('grant-chains.json');
  const resolveKey = await resolverFor(file);
  for (const v of file.vectors) {
    it(`${v.id}: ${v.description}`, async () => {
      const card = (await verify(v.card, { resolveKey, now: v.now, expectTyp: 'avow-card+jwt' })).payload;
      const r = await verifyGrantChain(v.chain, { resolveKey, now: v.now, card });
      expect({ ok: r.ok, error: r.code }).toEqual({ ok: v.expect.ok, error: v.expect.error });
      if (v.expect.effective_scopes) expect(r.effective?.scopes).toEqual(v.expect.effective_scopes);
      if (v.expect.effective_exp) expect(r.effective?.exp).toBe(v.expect.effective_exp);
      if (v.expect.effective_limits) expect(r.effective?.limits).toEqual(v.expect.effective_limits);
    });
  }
});

describe('conformance: check-action.json', async () => {
  const file = load('check-action.json');
  const resolveKey = await resolverFor(file);
  for (const v of file.vectors) {
    it(`${v.id}: ${v.description}`, async () => {
      const seen = memoryReplayStore();
      for (const [i, step] of v.steps.entries()) {
        const r = await checkAction({ ...step, resolveKey, seen });
        const got: Record<string, unknown> = { step: i, status: r.status };
        const want: Record<string, unknown> = { step: i, status: step.expect.status };
        if (step.expect.error) {
          got.error = r.code;
          want.error = step.expect.error;
        }
        if (step.expect.needs_confirmation !== undefined) {
          got.needs_confirmation = r.needsConfirmation;
          want.needs_confirmation = step.expect.needs_confirmation;
        }
        expect(got, r.reason).toEqual(want);
      }
    });
  }
});

describe('conformance: receipt-chains.json', async () => {
  const file = load('receipt-chains.json');
  const resolveKey = await resolverFor(file);
  for (const v of file.vectors) {
    it(`${v.id}: ${v.description}`, async () => {
      const r = await verifyReceiptChain(v.receipts, { resolveKey, now: file.now });
      expect({ ok: r.ok, brokenAt: r.brokenAt, error: r.code }).toEqual({ ok: v.expect.ok, brokenAt: v.expect.broken_at, error: v.expect.error });
      if (v.expect.head) expect(r.head).toBe(v.expect.head);
    });
  }
});

describe('conformance: hash.json', () => {
  const file = load('hash.json');
  for (const v of file.vectors) {
    it(v.id, async () => {
      const input = v.input_hex !== undefined ? Uint8Array.from(Buffer.from(v.input_hex, 'hex')) : v.input;
      expect(await hash(input)).toBe(v.expect);
    });
  }
});

describe('conformance: tools.json', async () => {
  const file = load('tools.json');
  const card = (await verify(file.card, { resolveKey: domainResolver, now: file.now, expectTyp: 'avow-card+jwt' })).payload;
  for (const v of file.canonical_json) {
    it(`canonical ${v.id}`, () => expect(canonicalJson(v.input)).toBe(v.expect));
  }
  for (const v of file.tool_hashes) {
    it(`tool hash ${v.id}`, async () => {
      expect(await hash(v.canonical)).toBe(v.expect);
      expect(await toolDescriptionHash(v.tool)).toBe(v.expect);
    });
  }
  for (const v of file.vectors) {
    it(`${v.id}: ${v.description}`, async () => {
      const r = await checkTool(card, v.tool, { server: v.server });
      expect({ ok: r.ok, error: r.code }).toEqual({ ok: v.expect.ok, error: v.expect.error });
    });
  }
});

describe('conformance: limits.json', () => {
  const file = load('limits.json');
  for (const v of file.limits_widening) {
    it(`widening ${v.id}`, () => expect(limitsWidening(v.child, v.parent) !== null).toBe(v.expect.widened));
  }
  for (const v of file.vectors) {
    it(`contact ${v.id}`, () => expect(contactAllowed(v.history, v.limit, file.now)).toBe(v.expect.allowed));
  }
});

describe('conformance: actions.json', () => {
  const file = load('actions.json');
  for (const v of file.scope_covers) {
    it(`covers ${v.id}`, () => expect(scopeCovers(v.granted, v.requested)).toBe(v.expect));
  }
  for (const v of file.deny) {
    it(`deny ${v.id}`, () => {
      // The deny rule from AP-0001, built from SDK scope functions. The TS SDK has no ActionGuard;
      // the Python conformance test runs these same vectors through the real guard.
      expect(scopeAllowed(v.scopes, v.action) && !scopeAllowed(v.deny, v.action)).toBe(v.expect_allowed);
    });
  }
});
