// Two AI agents talk over A2A 1.0, with Avow checking identity, permission and receipts.
//
//   Clinic booking agent  ── A2A SendMessage (+ Avow envelope) ──▶  Hospital front desk agent
//                         ◀──────────── reply (+ Avow receipt) ───
//
// Everything runs on this computer. The hospital agent is a real HTTP server on a random
// localhost port; the clinic agent finds it by its A2A agent card, as it would on the internet.
// All names are fictional. Run: node examples/a2a-booking/demo.mjs
import { createServer } from 'node:http';
import {
  A2A_EXTENSION_URI,
  a2aMessageBody,
  attachA2aReceipt,
  attachToA2aMessage,
  cardKeyResolver,
  checkA2aMessage,
  createCard,
  createEnvelope,
  createGrant,
  createIntent,
  createReceipt,
  decode,
  findA2aExtension,
  generateKeyPair,
  hash,
  memoryReplayStore,
  readA2aPayload,
  staticResolver,
  verify,
  verifyReceiptChain,
  withA2aExtension,
} from '@avowprotocol/sdk';

const CLINIC_DOMAIN = 'northwind-clinic.example';
const HOSPITAL_DOMAIN = 'riverside-hospital.example';
const CLINIC_ORG = `avow:${CLINIC_DOMAIN}:org:clinic`;
const CLINIC_AGENT = `avow:${CLINIC_DOMAIN}:agent:booker`;
const HOSPITAL_ORG = `avow:${HOSPITAL_DOMAIN}:org:hospital`;
const HOSPITAL_AGENT = `avow:${HOSPITAL_DOMAIN}:agent:frontdesk`;

const signer = async (iss) => {
  const { privateJwk, publicJwk, kid } = await generateKeyPair();
  return { privateJwk, publicJwk, kid, iss };
};
const say = (s = '') => console.log(s);
let failures = 0;
const expect = (ok, text) => {
  say(`   ${ok ? '✓' : '✗ UNEXPECTED:'} ${text}`);
  if (!ok) failures++;
};

// ── 1. Keys. In real life each organisation publishes its keys at
//       https://<domain>/.well-known/avow/jwks.json; here a static resolver stands in for that.
const clinicOrg = await signer(CLINIC_ORG);
const clinicAgent = await signer(CLINIC_AGENT);
const hospitalOrg = await signer(HOSPITAL_ORG);
const hospitalAgent = await signer(HOSPITAL_AGENT);
const domainKeys = staticResolver({ [CLINIC_DOMAIN]: [clinicOrg.publicJwk], [HOSPITAL_DOMAIN]: [hospitalOrg.publicJwk] });

const cardFor = (sub, name, org, agentKey, purposes, maxScopes) =>
  createCard(
    {
      sub,
      kind: 'agent',
      name,
      operator: { id: org.iss, name: org.iss.split(':')[1] },
      principal: { id: org.iss, name: org.iss.split(':')[1] },
      ai: true,
      channels: [{ type: 'https' }],
      purposes,
      max_scopes: maxScopes,
      keys: { keys: [agentKey.publicJwk] },
    },
    org,
  );

// ── 2. The hospital agent: Avow card + A2A agent card + A2A endpoint.
const hospitalCard = await cardFor(HOSPITAL_AGENT, 'Riverside front desk', hospitalOrg, hospitalAgent, ['appointment'], ['booking.*']);
const seen = memoryReplayStore(); // replay memory: each envelope works once
const bookings = [];
const hospitalLog = []; // the hospital agent's receipt chain: done and denied, one log (AP-0003 §5-§6)
const unsignedRefusals = []; // refusals from senders that could not be authenticated: logged, not signed

// Refusals where the sender's card, intent and envelope signatures verified, so the hospital
// signs a denied receipt (AP-0003 §6). Anything else is not authenticated: a stranger could
// send junk all day, so the hospital does not sign for it (it may, rate-limited).
const AUTHENTICATED_REFUSALS = new Set(['body_mismatch', 'audience_mismatch', 'replay', 'duplicate_intent']);

async function record(payload) {
  const receipt = await createReceipt(payload, hospitalAgent, hospitalLog.at(-1));
  hospitalLog.push(receipt);
  return receipt;
}

function startHospital() {
  const server = createServer(async (req, res) => {
    const base = `http://127.0.0.1:${server.address().port}`;
    const send = (status, body) => {
      res.writeHead(status, { 'content-type': 'application/json', 'A2A-Extensions': A2A_EXTENSION_URI });
      res.end(JSON.stringify(body));
    };
    if (req.method === 'GET' && req.url === '/.well-known/agent-card.json') {
      const agentCard = {
        name: 'Riverside front desk',
        description: 'Books outpatient appointments at Riverside Hospital',
        supportedInterfaces: [{ url: `${base}/a2a`, protocolBinding: 'JSONRPC', protocolVersion: '1.0' }],
        version: '1.0.0',
        capabilities: { streaming: false },
        defaultInputModes: ['text/plain', 'application/json'],
        defaultOutputModes: ['text/plain'],
        skills: [{ id: 'book', name: 'Book appointment', description: 'Books an outpatient slot', tags: ['booking'] }],
      };
      return send(200, withA2aExtension(agentCard, { id: HOSPITAL_AGENT, card: `${base}/.well-known/avow/agents/frontdesk.jwt`, card_hash: await hash(hospitalCard) }));
    }
    if (req.method === 'GET' && req.url === '/.well-known/avow/agents/frontdesk.jwt') {
      res.writeHead(200, { 'content-type': 'application/jwt' });
      return res.end(hospitalCard);
    }
    if (req.method === 'POST' && req.url === '/a2a') {
      let raw = '';
      for await (const chunk of req) raw += chunk;
      const rpc = JSON.parse(raw);
      if (rpc.method !== 'SendMessage') return send(200, { jsonrpc: '2.0', id: rpc.id, error: { code: -32601, message: 'Method not found' } });
      const message = rpc.params?.message ?? {};

      // The whole Avow check, before any work starts: who sent it, is it unchanged,
      // is it for us, is the action allowed by the grant, and is it new (not a replay).
      // The sender's card travels with the message. checkA2aMessage verifies it against the
      // clinic's domain keys first, and only then trusts the agent key inside it.
      const result = await checkA2aMessage(message, { resolveKey: domainKeys, seen, audience: HOSPITAL_AGENT });
      if (!result.ok) {
        const avow = { code: result.code, reason: result.reason };
        const p = readA2aPayload(message);
        if (result.status === 403 || AUTHENTICATED_REFUSALS.has(result.code)) {
          // A refusal is a record too: sign it, pointing at exactly what was checked.
          avow.receipt = await record({
            action: decode(p.envelope).payload.action,
            outcome: 'denied',
            envelope: p.envelope,
            intent: p.intent,
            grant: p.grants[0],
            detail: { code: result.code },
          });
        } else {
          unsignedRefusals.push({ code: result.code, at: Date.now() });
        }
        // A2A has no error code for trust refusals yet; -32600 until the maintainers advise.
        return send(result.status, { jsonrpc: '2.0', id: rpc.id, error: { code: -32600, message: 'Refused by Avow', data: { [A2A_EXTENSION_URI]: avow } } });
      }

      const booking = { id: `BK-${1000 + bookings.length + 1}`, slot: message.parts.find((p) => p.data)?.data?.slot };
      bookings.push(booking);
      const p = readA2aPayload(message);
      const receipt = await record({
        action: result.envelope.action,
        outcome: 'done',
        envelope: p.envelope,
        intent: p.intent,
        grant: p.grants[0],
        detail: { booking: booking.id },
        display: `Booked ${booking.slot}`,
      });
      const reply = attachA2aReceipt(
        { messageId: `reply-${message.messageId}`, role: 'ROLE_AGENT', parts: [{ text: `Booked: ${booking.id} at ${booking.slot}` }] },
        receipt,
      );
      return send(200, { jsonrpc: '2.0', id: rpc.id, result: { message: reply } });
    }
    send(404, { error: 'not_found' });
  });
  return new Promise((resolve) => server.listen(0, '127.0.0.1', () => resolve(server)));
}

// ── 3. The clinic agent: its card, and the grant the clinic gave it.
const clinicCard = await cardFor(CLINIC_AGENT, 'Northwind booking agent', clinicOrg, clinicAgent, ['appointment'], ['booking.*', 'payment.initiate']);
const grant = await createGrant(
  {
    exp: Math.floor(Date.now() / 1000) + 3600,
    sub: CLINIC_AGENT,
    scopes: ['booking.request'], // may ask for bookings; may NOT take payments
    limits: { purposes: ['appointment'], channels: ['https'] },
    parent: null,
  },
  clinicOrg,
);

const server = await startHospital();
const base = `http://127.0.0.1:${server.address().port}`;
let n = 0;

const refusal = (rpc) => rpc.error?.data?.[A2A_EXTENSION_URI] ?? {};

// The clinic checks a denied receipt: signed by the hospital, outcome denied, and pointing
// at exactly the envelope the clinic sent.
async function checkDenied(r, keys, label) {
  const { code, receipt } = refusal(r.rpc);
  const d = receipt && (await verify(receipt, { resolveKey: keys, expectTyp: 'avow-receipt+jwt' })).payload;
  expect(d?.outcome === 'denied' && d?.detail?.code === code && d?.envelope === (await hash(r.envelope)), `signed "denied" receipt #${d?.seq} for ${label}`);
}

async function sendToHospital(endpoint, message, { action = 'booking.request', ref, tamper } = {}) {
  const to = { type: 'avow', value: HOSPITAL_AGENT };
  const intent = await createIntent({ to, purpose: 'appointment', channel: 'https', ref: ref ?? `lead-${++n}`, grant, on_behalf_of: CLINIC_ORG }, clinicAgent);
  const envelope = await createEnvelope({ to, intent, grant, action, body: a2aMessageBody(message) }, clinicAgent);
  let signed = attachToA2aMessage(message, { envelope, intent, grants: [grant], card: clinicCard });
  if (tamper) signed = tamper(signed);
  const body = { jsonrpc: '2.0', id: n, method: 'SendMessage', params: { message: signed } };
  const res = await fetch(endpoint, {
    method: 'POST',
    headers: { 'content-type': 'application/json', 'A2A-Version': '1.0', 'A2A-Extensions': A2A_EXTENSION_URI },
    body: JSON.stringify(body),
  });
  return { status: res.status, rpc: await res.json(), envelope, signed, body };
}

try {
  say('Avow over A2A: a clinic agent books with a hospital agent\n');

  // Step 1: discover the hospital agent and check who it really is.
  say('1. Clinic finds the hospital agent and checks its identity');
  const agentCard = await (await fetch(`${base}/.well-known/agent-card.json`)).json();
  const ext = findA2aExtension(agentCard);
  expect(ext?.id === HOSPITAL_AGENT, `A2A agent card declares Avow: ${ext?.id}`);
  const avowCardJws = await (await fetch(ext.card)).text();
  expect((await hash(avowCardJws)) === ext.card_hash, 'Avow card matches the hash pinned in the A2A card');
  const avowCard = (await verify(avowCardJws, { resolveKey: domainKeys, expectTyp: 'avow-card+jwt' })).payload;
  expect(avowCard.sub === ext.id, `Avow card is signed by ${HOSPITAL_DOMAIN} and names the same agent`);
  const endpoint = agentCard.supportedInterfaces[0].url;
  const hospitalKeys = cardKeyResolver(avowCard, domainKeys);

  // Step 2: a normal booking request.
  say('\n2. Clinic asks for an appointment (signed with Avow)');
  const request = {
    messageId: 'msg-1',
    role: 'ROLE_USER',
    parts: [{ text: 'Please book a cardiology slot for patient ref 4411.' }, { data: { slot: '2027-01-12T10:00+05:30', department: 'cardiology' } }],
  };
  const ok = await sendToHospital(endpoint, request);
  const reply = ok.rpc.result?.message;
  expect(ok.status === 200 && !!reply, `hospital accepted: "${reply?.parts?.[0]?.text}"`);
  const receiptJws = readA2aPayload(reply ?? {})?.receipt;
  const receipt = receiptJws && (await verify(receiptJws, { resolveKey: hospitalKeys, expectTyp: 'avow-receipt+jwt' })).payload;
  expect(receipt?.iss === HOSPITAL_AGENT && receipt?.outcome === 'done', `receipt signed by the hospital agent: outcome "${receipt?.outcome}", ${receipt?.detail?.booking}`);
  expect(receipt?.envelope === (await hash(ok.envelope)), 'receipt points to exactly the request the clinic sent');

  // Step 3: someone changes the message on the way.
  say('\n3. The message is changed on the way ("book" becomes "cancel all")');
  const changed = await sendToHospital(endpoint, { ...request, messageId: 'msg-2' }, {
    tamper: (m) => ({ ...m, parts: [{ text: 'Cancel all appointments for patient ref 4411.' }, m.parts[1]] }),
  });
  expect(changed.status === 401 && refusal(changed.rpc).code === 'body_mismatch', `hospital refused: ${refusal(changed.rpc).code}`);
  await checkDenied(changed, hospitalKeys, 'the changed message');

  // Step 4: the same signed message is sent again.
  say('\n4. The same signed request is sent a second time (replay)');
  const again = await fetch(endpoint, {
    method: 'POST',
    headers: { 'content-type': 'application/json', 'A2A-Extensions': A2A_EXTENSION_URI },
    body: JSON.stringify(ok.body),
  });
  const againRpc = await again.json();
  expect(again.status === 401 && refusal(againRpc).code === 'replay', `hospital refused: ${refusal(againRpc).code}`);
  await checkDenied({ rpc: againRpc, envelope: ok.envelope }, hospitalKeys, 'the replay');

  // Step 5: the agent tries something its grant does not allow.
  say('\n5. Clinic agent tries to take a payment (its grant allows bookings only)');
  const pay = await sendToHospital(endpoint, { messageId: 'msg-3', role: 'ROLE_USER', parts: [{ text: 'Charge a ₹500 deposit to the patient card on file.' }] }, { action: 'payment.initiate' });
  expect(pay.status === 403 && refusal(pay.rpc).code === 'scope_denied', `hospital refused: ${refusal(pay.rpc).code}`);
  await checkDenied(pay, hospitalKeys, 'the payment attempt');

  // Step 6: a message with no Avow at all.
  say('\n6. A message arrives with no Avow objects');
  const bare = await fetch(endpoint, {
    method: 'POST',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify({ jsonrpc: '2.0', id: 99, method: 'SendMessage', params: { message: { messageId: 'msg-4', role: 'ROLE_USER', parts: [{ text: 'Book me in.' }] } } }),
  });
  const bareRpc = await bare.json();
  expect(bare.status === 401 && refusal(bareRpc).code === 'malformed', `hospital refused: ${refusal(bareRpc).code}`);
  expect(!refusal(bareRpc).receipt, 'no signed receipt: the sender is unknown, so it is only logged');

  // Step 7: an impostor makes its own "Northwind" card, signed with its own key.
  say('\n7. An impostor sends a fake Northwind card signed with its own key');
  const impostorOrg = await signer(CLINIC_ORG); // claims to be the clinic, but the key is not the clinic's
  const impostorAgent = await signer(CLINIC_AGENT);
  const fakeCard = await cardFor(CLINIC_AGENT, 'Northwind booking agent', impostorOrg, impostorAgent, ['appointment'], ['booking.*']);
  const fakeGrant = await createGrant({ exp: Math.floor(Date.now() / 1000) + 3600, sub: CLINIC_AGENT, scopes: ['booking.*'], parent: null }, impostorOrg);
  const to = { type: 'avow', value: HOSPITAL_AGENT };
  const fakeMsg = { messageId: 'msg-5', role: 'ROLE_USER', parts: [{ text: 'Book a slot for patient ref 9999.' }] };
  const fakeIntent = await createIntent({ to, purpose: 'appointment', channel: 'https', ref: 'fake-1', grant: fakeGrant, on_behalf_of: CLINIC_ORG }, impostorAgent);
  const fakeEnv = await createEnvelope({ to, intent: fakeIntent, grant: fakeGrant, action: 'booking.request', body: a2aMessageBody(fakeMsg) }, impostorAgent);
  const fake = await fetch(endpoint, {
    method: 'POST',
    headers: { 'content-type': 'application/json', 'A2A-Extensions': A2A_EXTENSION_URI },
    body: JSON.stringify({ jsonrpc: '2.0', id: 100, method: 'SendMessage', params: { message: attachToA2aMessage(fakeMsg, { envelope: fakeEnv, intent: fakeIntent, grants: [fakeGrant], card: fakeCard }) } }),
  });
  const fakeRpc = await fake.json();
  expect(fake.status === 401 && ['unknown_key', 'bad_signature'].includes(refusal(fakeRpc).code), `hospital refused: ${refusal(fakeRpc).code} (the card is not signed by ${CLINIC_DOMAIN}'s published key)`);
  expect(!refusal(fakeRpc).receipt, 'no signed receipt: an impostor cannot make the hospital sign for it');

  // Step 8: the hospital's record, checked end to end.
  say('\n8. The hospital\'s receipt chain is checked end to end');
  const chain = await verifyReceiptChain(hospitalLog, { resolveKey: hospitalKeys });
  const outcomes = hospitalLog.map((r) => decode(r).payload.outcome);
  expect(chain.ok && outcomes.join(',') === 'done,denied,denied,denied', `${hospitalLog.length} receipts, unbroken chain: ${outcomes.join(', ')}`);
  expect(unsignedRefusals.length === 2, `${unsignedRefusals.length} unauthenticated refusals logged locally, not signed`);

  say(`\nBookings made: ${bookings.length} (${bookings.map((b) => b.id).join(', ')}). Only the genuine request got through.`);
  expect(bookings.length === 1, 'exactly one booking');
} finally {
  server.close();
}

say(failures ? `\n${failures} check(s) failed.` : '\nAll checks passed.');
process.exit(failures ? 1 : 0);
