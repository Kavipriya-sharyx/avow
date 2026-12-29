// Helper for test_interop.py: runs the TypeScript reference SDK (packages/sdk/dist).
// Reads {"sdk": "<path to dist/index.js>", "op": ..., ...} on stdin, writes JSON on stdout.
import { pathToFileURL } from 'node:url';

const input = JSON.parse(await new Promise((resolve) => {
  let s = '';
  process.stdin.setEncoding('utf8');
  process.stdin.on('data', (c) => (s += c));
  process.stdin.on('end', () => resolve(s));
}));
const avow = await import(pathToFileURL(input.sdk).href);

async function run(req) {
  switch (req.op) {
    case 'verify_world': {
      // Verify objects made by Python: each object, the grant chain, the receipt chain, and checkAction.
      const { world: w } = req;
      const resolveKey = avow.staticResolver(w.domains);
      const card = (await avow.verify(w.card, { resolveKey, now: w.now, expectTyp: avow.TYP.card })).payload;
      const agentCard = (await avow.verify(w.agent_card, { resolveKey, now: w.now, expectTyp: avow.TYP.card })).payload;
      // Agent keys come from the agents' cards (the delegating agent signs the child grant).
      const agentKeys = avow.cardKeyResolver([card, agentCard], resolveKey);
      const out = {};
      for (const [name, jws] of Object.entries(w.objects)) {
        out[name] = await avow.tryVerify(jws, { resolveKey: agentKeys, now: w.now });
        if (out[name].ok) out[name] = { ok: true, payload: out[name].payload };
      }
      const chain = await avow.verifyGrantChain(w.grants, { resolveKey: agentKeys, now: w.now, card });
      const receipts = await avow.verifyReceiptChain(w.receipts, { resolveKey: agentKeys, now: w.now });
      const seen = avow.memoryReplayStore();
      const checks = [];
      for (let i = 0; i < 2; i++) {
        const r = await avow.checkAction({
          envelope: w.envelope, intent: w.intent, grants: w.grants, card: w.card, body: w.body,
          resolveKey: avow.cardKeyResolver(agentCard, resolveKey), now: w.now, seen,
        });
        checks.push({ ok: r.ok, status: r.status, code: r.code ?? null, needsConfirmation: r.needsConfirmation ?? null });
      }
      // Re-sign the same payloads with the same keys: Ed25519 is deterministic, so the
      // TypeScript SDK must produce byte-identical JWSs.
      const resigned = {};
      for (const [name, { typ, payload, signer }] of Object.entries(w.resign)) {
        resigned[name] = await avow.signObject(typ, payload, signer);
      }
      return {
        objects: out,
        chain: { ok: chain.ok, code: chain.code ?? null, effective: chain.effective ?? null },
        receipts: { ok: receipts.ok, code: receipts.code ?? null, head: receipts.head ?? null },
        checks,
        resigned,
      };
    }
    case 'make_world': {
      // Build a small world with the TypeScript SDK for Python to verify.
      const now = req.now;
      const signer = async (iss) => {
        const k = await avow.generateKeyPair();
        return { privateJwk: k.privateJwk, publicJwk: k.publicJwk, kid: k.kid, iss };
      };
      const operator = await signer('avow:ops.example:org:ops');
      const principal = await signer('avow:clinic.example:org:clinic');
      const agent = await signer('avow:ops.example:agent:mira');
      const helper = await signer('avow:ops.example:agent:helper');
      const cardFor = (sub, key) => avow.createCard({
        iat: now - 86400, sub, kind: 'agent', name: sub.split(':').pop(),
        operator: { id: operator.iss, name: 'Ops' }, principal: { id: principal.iss, name: 'Clinic' }, ai: true,
        channels: [{ type: 'voice' }, { type: 'https' }],
        purposes: ['appointment', 'support'],
        max_scopes: ['message.send', 'booking.*', 'agent.delegate'],
        keys: { keys: [key] },
        display: 'Mira books appointments for the clinic. ✓ ünïcode',
      }, operator);
      const card = await cardFor(agent.iss, agent.publicJwk);
      const helperCard = await cardFor(helper.iss, helper.publicJwk);
      const root = await avow.createGrant({
        iat: now - 3600, exp: now + 86400, sub: agent.iss,
        scopes: ['booking.*', 'message.send', 'agent.delegate'],
        limits: { purposes: ['appointment', 'support'], hours: { tz: 'Asia/Kolkata', from: '00:00', to: '24:00' }, countries: ['IN'], max_amount: { value: 1500.5, currency: 'INR' } },
        confirm: ['booking.create'],
      }, principal);
      const child = await avow.createGrant({
        iat: now - 60, exp: now + 3600, sub: helper.iss, scopes: ['booking.request', 'booking.create'], parent: root,
        limits: { max_contacts_per_person: { count: 2, days: 7 } },
      }, agent);
      const intent = await avow.createIntent({
        iat: now - 10, to: { type: 'tel', value: '+919876543210' }, purpose: 'appointment', on_behalf_of: principal.iss,
        channel: 'voice', ref: 'appt-42', grant: child,
      }, helper);
      const body = '{"slot":"2026-12-22T10:00+05:30","note":"Größe 🦷"}';
      const envelope = await avow.createEnvelope({
        iat: now - 5, to: { type: 'tel', value: '+919876543210' }, intent, grant: child, action: 'booking.create', body,
      }, helper);
      const r1 = await avow.createReceipt({ iat: now - 4, action: 'booking.create', outcome: 'done', envelope, intent, grant: child }, operator);
      const r2 = await avow.createReceipt({ iat: now - 3, action: 'message.send', outcome: 'done', detail: { n: 1e21, f: 0.1 } }, operator, r1);
      const r3 = await avow.createReceipt({ iat: now - 2, action: 'message.send', outcome: 'failed' }, operator, r2);
      return {
        now, card, helperCard, grants: [child, root], intent, envelope, body, receipts: [r1, r2, r3],
        domains: { 'ops.example': [operator.publicJwk], 'clinic.example': [principal.publicJwk] },
        heads: { receipts: await avow.hash(r3) },
      };
    }
    case 'canonical': {
      const out = [];
      for (const v of req.values) out.push({ json: avow.canonicalJson(v), hash: await avow.hash(avow.canonicalJson(v)) });
      const tools = [];
      for (const t of req.tools) tools.push(await avow.toolDescriptionHash(t));
      return { out, tools };
    }
    case 'a2a_check': {
      // Check an A2A message signed by Python.
      const card = (await avow.verify(req.card, { resolveKey: avow.staticResolver(req.domains), now: req.now })).payload;
      const resolveKey = avow.cardKeyResolver(card, avow.staticResolver(req.domains));
      const r = await avow.checkA2aMessage(req.message, { resolveKey, now: req.now, audience: req.audience });
      return { ok: r.ok, status: r.status, code: r.code ?? null, body: avow.a2aMessageBody(req.message) };
    }
    case 'a2a_sign': {
      // Sign an A2A message with the TypeScript SDK, for Python to check.
      const s = { privateJwk: req.signer.private_jwk, kid: req.signer.kid, iss: req.signer.iss };
      const envelope = await avow.createEnvelope(
        { to: req.to, intent: req.intent, grant: req.grant, action: req.action, body: avow.a2aMessageBody(req.message), iat: req.now - 1 }, s);
      return { message: avow.attachToA2aMessage(req.message, { envelope, intent: req.intent, grants: [req.grant], card: req.card }) };
    }
    default:
      throw new Error(`unknown op ${req.op}`);
  }
}

process.stdout.write(JSON.stringify(await run(input)));
