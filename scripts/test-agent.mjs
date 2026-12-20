#!/usr/bin/env node
// Team test helper: registers a self-asserted (L0) test agent on an Avow registry and issues verify codes.
//
//   npm install && npm run build            (once, from the repo root)
//   node scripts/test-agent.mjs --tester priya
//   node scripts/test-agent.mjs --tester priya --to +919876543210 --purpose appointment --minutes 30
//
// Keys are kept in ./avow-test-keys/<tester>.json so the same agent is reused on every run.
// Everything is labelled "(team test)" and uses the made-up domain <tester>.team-test.example.
import { createCard, createIntent, generateKeyPair } from '../packages/sdk/dist/index.js';
import { mkdirSync, readFileSync, writeFileSync, existsSync } from 'node:fs';
import { parseArgs } from 'node:util';

process.on('uncaughtException', (e) => {
  console.log(`Stopped before sending: ${e.code ?? 'error'}: ${e.message}`);
  process.exit(1);
});

const { values: a } = parseArgs({
  options: {
    tester: { type: 'string' },
    registry: { type: 'string', default: 'https://avowprotocol.dev' },
    to: { type: 'string', default: '+919000000001' },
    channel: { type: 'string', default: 'voice' },
    purpose: { type: 'string', default: 'appointment' },
    text: { type: 'string', default: 'Confirming your test appointment.' },
    minutes: { type: 'string', default: '60' },
    'show-jws': { type: 'boolean', default: false },
    help: { type: 'boolean', short: 'h', default: false },
  },
});

if (a.help || !a.tester || !/^[a-z0-9-]{2,30}$/.test(a.tester)) {
  console.log(`Usage: node scripts/test-agent.mjs --tester <your-name> [options]

  --tester <name>     lowercase letters, digits, dashes (required)
  --to <number>       the "person called", E.164 (default +919000000001, a dummy)
  --channel <c>       voice | whatsapp | sms | https (default voice)
  --purpose <p>       appointment | support | sales_followup (the card allows these three;
                      anything else tests the purpose_not_allowed rejection)
  --text <words>      what the call is about, shown on the verify page
  --minutes <n>       how long the code is valid (default 60; over 10080 = 7 days is rejected)
  --registry <url>    default https://avowprotocol.dev
  --show-jws          also print the signed Agent Card and Intent (for avow_verify / the JWS box)`);
  process.exit(a.help ? 0 : 2);
}

const base = a.registry.replace(/\/+$/, '');
const domain = `${a.tester}.team-test.example`;
const keyFile = `avow-test-keys/${a.tester}.json`;

async function post(path, body) {
  const r = await fetch(base + path, { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(body) });
  return { status: r.status, body: await r.json().catch(() => ({})) };
}

let keys;
if (existsSync(keyFile)) keys = JSON.parse(readFileSync(keyFile, 'utf8'));
else {
  keys = { operator: await generateKeyPair(), agent: await generateKeyPair() };
  mkdirSync('avow-test-keys', { recursive: true });
  writeFileSync(keyFile, JSON.stringify(keys, null, 2), { mode: 0o600 });
}
const operator = { ...keys.operator, iss: `avow:${domain}:org:team-test` };
const agent = { ...keys.agent, iss: `avow:${domain}:agent:asha` };

const card = await createCard(
  {
    sub: agent.iss,
    kind: 'agent',
    name: `Asha (${a.tester} team test)`,
    description: 'A test agent used by the SharyX team to test Avow. Not a real service.',
    operator: { id: operator.iss, name: `Team Test Clinic (${a.tester})` },
    ai: true,
    channels: [{ type: 'voice' }, { type: 'whatsapp' }, { type: 'sms' }, { type: 'https' }],
    purposes: ['appointment', 'support', 'sales_followup'],
    max_scopes: ['message.send', 'booking.*'],
    keys: { keys: [agent.publicJwk] },
    opt_out: { say: 'stop calling me' },
  },
  operator,
);
const reg = await post('/api/v1/cards', { jws: card, jwks: { keys: [operator.publicJwk] } });
if (reg.status >= 300) {
  console.error(`Card registration failed: HTTP ${reg.status}`, reg.body);
  process.exit(1);
}
console.log(`Agent:    ${agent.iss}  (level ${reg.body.level}, ${reg.status === 201 ? 'new' : 'updated'})`);

const now = Math.floor(Date.now() / 1000);
const intent = await createIntent(
  {
    to: { type: a.channel === 'https' ? 'url' : a.channel === 'voice' || a.channel === 'sms' ? 'tel' : a.channel, value: a.to },
    purpose: a.purpose,
    purpose_text: a.text,
    on_behalf_of: operator.iss,
    basis: 'contract',
    channel: a.channel,
    ref: `team-test-${a.tester}-${Date.now()}`,
    exp: now + Number(a.minutes) * 60,
  },
  agent,
);
const r = await post('/api/v1/intents', { jws: intent });
if (r.status >= 300) {
  console.log(`Intent:   REJECTED, HTTP ${r.status}: ${r.body.error}${r.body.detail ? ` (${r.body.detail})` : ''}`);
} else {
  console.log(`Code:     ${r.body.spoken}   (say it as: ${r.body.spoken.split('').join(' ').replace(/ {3}/g, ', ')})`);
  console.log(`Check:    ${r.body.verify_url}`);
  console.log(`Expires:  ${new Date(r.body.expires_at * 1000).toLocaleString()}`);
}
if (a['show-jws']) {
  console.log(`\nAgent Card JWS:\n${card}\n\nIntent JWS:\n${intent}`);
}
process.exit(r.status >= 300 ? 1 : 0);
