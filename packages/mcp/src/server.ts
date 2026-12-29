import { McpServer } from '@modelcontextprotocol/sdk/server/mcp.js';
import {
  checkAction,
  checkTool,
  decode,
  toolDescriptionHash,
  tryVerify,
  verify,
  verifyGrantChain,
  verifyReceiptChain,
  wellKnownResolver,
  wellKnownRevocations,
  type CardPayload,
  type KeyResolver,
  type RevocationChecker,
} from '@avowprotocol/sdk';
import { z } from 'zod';

export const VERSION = '0.2.1';
export const DEFAULT_REGISTRY = 'https://avowprotocol.dev';

type FetchLike = typeof globalThis.fetch;

export interface AvowMcpOptions {
  /** Public Avow registry used for verify codes and agent search. Default https://avowprotocol.dev. */
  registryUrl?: string;
  /** Key resolver; defaults to each issuer domain's /.well-known/avow/jwks.json. */
  resolveKey?: KeyResolver;
  /** Revocation check; defaults to each issuer domain's well-known revocation list. */
  isRevoked?: RevocationChecker;
  fetch?: FetchLike;
  /** Unix seconds, for tests. */
  now?: () => number;
}

const jws = z.string().min(10).describe('A compact JWS (three base64url parts separated by dots).');

const text = (value: unknown) => ({ content: [{ type: 'text' as const, text: JSON.stringify(value, null, 2) }] });

const toolShape = z
  .object({
    name: z.string().min(1),
    description: z.string().optional(),
    inputSchema: z.unknown().optional(),
  })
  .passthrough()
  .describe('A tool description exactly as the MCP server returned it in tools/list.');

/** Builds the Avow MCP server. It never holds signing keys: every tool only reads and verifies. */
export function createAvowMcpServer(opts: AvowMcpOptions = {}): McpServer {
  const doFetch: FetchLike = opts.fetch ?? globalThis.fetch.bind(globalThis);
  const registry = (opts.registryUrl ?? DEFAULT_REGISTRY).replace(/\/+$/, '');
  const resolveKey = opts.resolveKey ?? wellKnownResolver(doFetch);
  const isRevoked = opts.isRevoked ?? wellKnownRevocations(doFetch);
  const now = () => (opts.now ? opts.now() : undefined);

  const getJson = async (path: string) => {
    const res = await doFetch(`${registry}${path}`, { headers: { accept: 'application/json', 'user-agent': `avow-mcp/${VERSION}` } });
    const body = await res.json().catch(() => ({ error: 'bad_response', detail: `registry answered HTTP ${res.status}` }));
    return { status: res.status, body };
  };

  const server = new McpServer(
    { name: 'avow', version: VERSION },
    {
      instructions:
        'Avow is an open trust protocol for AI agents (https://avowprotocol.dev). Use these tools to check that an agent, call, message, ' +
        'permission or tool is genuine before trusting it. A result with ok/valid=false means DO NOT trust the object; say why using the ' +
        'returned code and reason. Never tell a user something is verified unless a tool returned ok/valid=true.',
    },
  );

  server.registerTool(
    'avow_lookup_code',
    {
      title: 'Check a call verify code',
      description:
        'Check a 6-digit Avow verify code that an AI caller or message gave. Answers whether the code was registered by a real agent, ' +
        'which company operates it, on whose behalf it acts and for what purpose. Use when someone says "an AI called me and gave me a code".',
      inputSchema: { code: z.string().describe('The 6-digit code; spaces and dashes are ignored.') },
      annotations: { readOnlyHint: true, openWorldHint: true },
    },
    async ({ code }) => {
      const digits = code.replace(/\D/g, '');
      if (!/^\d{6}$/.test(digits)) return text({ status: 'bad_code', message: 'A verify code has exactly 6 digits.' });
      const r = await getJson(`/api/v1/verify/code/${digits}`);
      return text(r.body);
    },
  );

  server.registerTool(
    'avow_find_agent',
    {
      title: 'Find registered agents',
      description:
        'Search the public Avow registry for AI agents registered by a domain or calling from a phone number. ' +
        'Use to see whether a company has registered agents, or whether a number that called belongs to a registered agent.',
      inputSchema: {
        domain: z.string().optional().describe('Operator domain, e.g. "example.com".'),
        number: z.string().optional().describe('Phone number in E.164 form, e.g. "+447700900123".'),
      },
      annotations: { readOnlyHint: true, openWorldHint: true },
    },
    async ({ domain, number }) => {
      if (!domain && !number) return text({ error: 'bad_request', detail: 'give a domain or a number' });
      const q = new URLSearchParams();
      if (domain) q.set('domain', domain.trim().toLowerCase());
      if (number) q.set('number', number.replace(/[\s()-]/g, ''));
      const r = await getJson(`/api/v1/agents?${q}`);
      return text(r.body);
    },
  );

  server.registerTool(
    'avow_verify',
    {
      title: 'Verify an Avow object',
      description:
        'Verify any signed Avow object (Agent Card, Intent, Grant, Envelope or Receipt): signature against the issuer domain\'s ' +
        'published keys, expiry, version and revocation. Returns who signed it and what it says.',
      inputSchema: {
        jws,
        expect_typ: z
          .enum(['avow-card+jwt', 'avow-intent+jwt', 'avow-grant+jwt', 'avow-env+jwt', 'avow-receipt+jwt'])
          .optional()
          .describe('Reject any other object type.'),
      },
      annotations: { readOnlyHint: true, openWorldHint: true },
    },
    async ({ jws: token, expect_typ }) => {
      let decoded: ReturnType<typeof decode>;
      try {
        decoded = decode(token);
      } catch (e) {
        return text({ valid: false, code: 'malformed', reason: (e as Error).message });
      }
      const v = await tryVerify(token, { resolveKey, isRevoked, now: now(), ...(expect_typ ? { expectTyp: expect_typ } : {}) });
      return text({
        valid: v.ok,
        ...(v.ok ? {} : { code: v.code, reason: v.reason }),
        typ: decoded.header.typ,
        issuer: (decoded.payload as { iss?: string }).iss ?? null,
        payload: decoded.payload,
      });
    },
  );

  server.registerTool(
    'avow_decode',
    {
      title: 'Decode an Avow object (no verification)',
      description: 'Show the header and payload of an Avow object WITHOUT checking the signature. Never treat the output as trusted; use avow_verify for that.',
      inputSchema: { jws },
      annotations: { readOnlyHint: true, openWorldHint: false },
    },
    async ({ jws: token }) => {
      try {
        return text({ verified: false, ...decode(token) });
      } catch (e) {
        return text({ error: 'malformed', reason: (e as Error).message });
      }
    },
  );

  server.registerTool(
    'avow_check_action',
    {
      title: 'Check an agent request',
      description:
        'Full receiver-side check of a request from an AI agent: Envelope, Intent, Grant chain and Agent Card together. Confirms the ' +
        'agent is who it claims, acts for the stated person, is allowed this action, and that the body was not changed. ' +
        'Returns ok, an HTTP-style status (200/401/403/409), and whether explicit human confirmation is needed.',
      inputSchema: {
        envelope: jws.describe('Envelope JWS (Avow-Envelope header).'),
        intent: jws.describe('Intent JWS.'),
        grants: z.array(z.string()).min(1).describe('Grant JWSs, leaf first.'),
        card: jws.describe("The acting agent's Agent Card JWS."),
        body: z.string().optional().describe('The exact message or HTTP body received. Omit for an empty body.'),
        audience: z.string().optional().describe('Your own Avow ID, if the request must be addressed to you.'),
        country: z.string().length(2).optional().describe('ISO country of the person contacted, if known.'),
        amount: z.object({ value: z.number(), currency: z.string().length(3) }).optional().describe('Money this action moves.'),
      },
      annotations: { readOnlyHint: true, openWorldHint: true },
    },
    async (a) => {
      const r = await checkAction({
        envelope: a.envelope,
        intent: a.intent,
        grants: a.grants,
        card: a.card,
        body: a.body ?? '',
        resolveKey,
        isRevoked,
        now: now(),
        ...(a.audience ? { audience: a.audience } : {}),
        ...(a.country ? { country: a.country.toUpperCase() } : {}),
        ...(a.amount ? { amount: a.amount } : {}),
      });
      return text(r);
    },
  );

  server.registerTool(
    'avow_verify_grant_chain',
    {
      title: 'Verify a permission chain',
      description:
        'Verify a chain of Avow Grants (permissions a person or company gave an agent, possibly delegated). Checks every signature, ' +
        'that each step only narrows permissions, and returns the effective scopes, limits and expiry.',
      inputSchema: {
        grants: z.array(z.string()).min(1).describe('Grant JWSs, leaf first.'),
        card: jws.optional().describe("The leaf agent's Agent Card JWS; enables principal/operator and max_scopes checks."),
      },
      annotations: { readOnlyHint: true, openWorldHint: true },
    },
    async ({ grants, card }) => {
      let cardPayload: CardPayload | undefined;
      if (card) {
        const c = await tryVerify(card, { resolveKey, isRevoked, now: now(), expectTyp: 'avow-card+jwt' });
        if (!c.ok) return text({ ok: false, code: c.code, reason: `agent card: ${c.reason}` });
        cardPayload = c.payload as CardPayload;
      }
      return text(await verifyGrantChain(grants, { resolveKey, isRevoked, now: now(), ...(cardPayload ? { card: cardPayload } : {}) }));
    },
  );

  server.registerTool(
    'avow_verify_receipts',
    {
      title: 'Verify an audit trail',
      description:
        'Verify a run of Avow Receipts (the tamper-evident log of what an agent did). Checks each signature and the hash chain; ' +
        'reports the first broken entry if anything was altered, removed or reordered.',
      inputSchema: { receipts: z.array(z.string()).min(1).describe('Receipt JWSs in log order.') },
      annotations: { readOnlyHint: true, openWorldHint: true },
    },
    async ({ receipts }) => text(await verifyReceiptChain(receipts, { resolveKey, now: now() })),
  );

  server.registerTool(
    'avow_check_tool',
    {
      title: 'Check an MCP tool is the signed one',
      description:
        'Defend against tool poisoning: check that an MCP tool description is exactly what the operator signed in their Agent Card. ' +
        'Fails if the tool is not listed or its name, description or input schema were changed.',
      inputSchema: {
        card: jws.describe("The operator's Agent Card JWS that lists signed tools."),
        tool: toolShape,
        server: z.string().optional().describe('URL or Avow ID of the MCP server the tool came from.'),
      },
      annotations: { readOnlyHint: true, openWorldHint: true },
    },
    async ({ card, tool, server: from }) => {
      let cardPayload: CardPayload;
      try {
        cardPayload = (await verify(card, { resolveKey, isRevoked, now: now(), expectTyp: 'avow-card+jwt' })).payload;
      } catch (e) {
        const err = e as { code?: string; message: string };
        return text({ ok: false, code: err.code ?? 'invalid', reason: `agent card: ${err.message}` });
      }
      return text(await checkTool(cardPayload, tool, from ? { server: from } : {}));
    },
  );

  server.registerTool(
    'avow_tool_hash',
    {
      title: 'Hash a tool description',
      description:
        'Compute the Avow hash of an MCP tool description (name, description, inputSchema). Operators put this hash in their Agent Card ' +
        'so clients can detect changed tools.',
      inputSchema: { tool: toolShape },
      annotations: { readOnlyHint: true, openWorldHint: false },
    },
    async ({ tool }) => {
      try {
        return text({ name: tool.name, hash: await toolDescriptionHash(tool) });
      } catch (e) {
        return text({ error: 'bad_tool', reason: (e as Error).message });
      }
    },
  );

  return server;
}
