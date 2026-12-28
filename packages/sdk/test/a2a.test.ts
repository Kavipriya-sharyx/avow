import { describe, expect, it } from 'vitest';
import {
  A2A_EXTENSION_URI,
  a2aMessageBody,
  attachA2aReceipt,
  attachToA2aMessage,
  cardKeyResolver,
  checkA2aMessage,
  createEnvelope,
  createIntent,
  createReceipt,
  decode,
  findA2aExtension,
  hash,
  memoryReplayStore,
  readA2aPayload,
  verify,
  withA2aExtension,
  type CardPayload,
} from '../src/index.js';
import { IDS, NOW, world } from './helpers.js';

// An A2A 1.0 agent card for the hospital's front desk agent (fields from a2a.proto, JSON names).
const hospitalAgentCard = {
  name: 'Front desk',
  description: 'Books outpatient appointments',
  supportedInterfaces: [{ url: 'https://hospital.example/a2a', protocolBinding: 'JSONRPC', protocolVersion: '1.0' }],
  version: '1.0.0',
  capabilities: { streaming: false, extensions: [{ uri: 'https://example.com/ext/other/v1', required: false }] },
  defaultInputModes: ['text/plain'],
  defaultOutputModes: ['text/plain'],
  skills: [{ id: 'book', name: 'Book appointment', description: 'Books a slot', tags: ['booking'] }],
};

const userMessage = {
  messageId: 'msg-1',
  contextId: 'ctx-1',
  role: 'ROLE_USER',
  parts: [{ text: 'Book Dr Rao, Tuesday 10:00, for patient ref 4411' }],
};

async function setup() {
  const w = await world();
  const resolveKey = cardKeyResolver([decode<CardPayload>(w.card).payload], w.resolveKey);
  const to = { type: 'avow' as const, value: IDS.receiver };
  const intent = await createIntent(
    { iat: NOW - 5, to, purpose: 'appointment', channel: 'https', ref: 'a2a-lead-1', grant: w.rootGrant, on_behalf_of: IDS.principal },
    w.agent,
  );
  const sign = async (message: Record<string, unknown>) => {
    const envelope = await createEnvelope({ to, intent, grant: w.rootGrant, action: 'booking.request', body: a2aMessageBody(message), iat: NOW - 1 }, w.agent);
    return attachToA2aMessage(message, { envelope, intent, grants: [w.rootGrant], card: w.card });
  };
  return { w, resolveKey, sign };
}

describe('A2A binding (AP-0003)', () => {
  it('declares and finds the Avow extension in an A2A agent card, keeping other extensions', async () => {
    const params = { id: IDS.receiver, card: 'https://hospital.example/.well-known/avow/agents/frontdesk.jwt', card_hash: await hash('card') };
    const card = withA2aExtension(hospitalAgentCard, params);
    const exts = (card.capabilities as { extensions: { uri: string; required?: boolean }[] }).extensions;
    expect(exts.map((e) => e.uri)).toEqual(['https://example.com/ext/other/v1', A2A_EXTENSION_URI]);
    expect(exts[1]!.required).toBe(false);
    expect(findA2aExtension(card)).toEqual(params);
    // Adding it again replaces, never duplicates.
    expect((withA2aExtension(card, params).capabilities as { extensions: unknown[] }).extensions).toHaveLength(2);
    expect(findA2aExtension(hospitalAgentCard)).toBeNull();
  });

  it('a signed A2A message passes, and the reply carries a verifiable receipt', async () => {
    const { w, resolveKey, sign } = await setup();
    const msg = await sign(userMessage);
    expect(msg.extensions).toEqual([A2A_EXTENSION_URI]);

    const r = await checkA2aMessage(msg, { resolveKey, now: NOW, seen: memoryReplayStore(), audience: IDS.receiver });
    expect(r).toMatchObject({ ok: true, status: 200 });

    const env = readA2aPayload(msg)!.envelope!;
    const receipt = await createReceipt({ iat: NOW, action: 'booking.request', outcome: 'done', envelope: env }, w.agent);
    const reply = attachA2aReceipt({ messageId: 'msg-2', role: 'ROLE_AGENT', parts: [{ text: 'Booked' }] }, receipt);
    expect(reply.extensions).toEqual([A2A_EXTENSION_URI]);
    const back = readA2aPayload(reply)!.receipt!;
    expect((await verify(back, { resolveKey, now: NOW })).payload).toMatchObject({ outcome: 'done', envelope: await hash(env) });

    // On a Task there is no `extensions` field, only metadata.
    const task = attachA2aReceipt({ id: 'task-1', status: { state: 'TASK_STATE_COMPLETED' } }, receipt);
    expect('extensions' in task).toBe(false);
    expect(readA2aPayload(task)!.receipt).toBe(receipt);
  });

  it('survives re-serialisation: key order and extra fields outside {messageId, parts} do not matter', async () => {
    const { resolveKey, sign } = await setup();
    const msg = await sign(userMessage);
    const reordered = JSON.parse(JSON.stringify({ taskId: 'task-9', ...msg, role: 'user' }));
    expect(await checkA2aMessage(reordered, { resolveKey, now: NOW })).toMatchObject({ ok: true });
  });

  it('refuses a message whose text was changed after signing', async () => {
    const { resolveKey, sign } = await setup();
    const msg = await sign(userMessage);
    const tampered = { ...msg, parts: [{ text: 'Cancel every appointment for patient ref 4411' }] };
    expect(await checkA2aMessage(tampered, { resolveKey, now: NOW })).toMatchObject({ ok: false, status: 401, code: 'body_mismatch' });
  });

  it('refuses a replayed message', async () => {
    const { resolveKey, sign } = await setup();
    const msg = await sign(userMessage);
    const seen = memoryReplayStore();
    expect(await checkA2aMessage(msg, { resolveKey, now: NOW, seen })).toMatchObject({ ok: true });
    expect(await checkA2aMessage(msg, { resolveKey, now: NOW, seen })).toMatchObject({ ok: false, code: 'replay' });
  });

  it('refuses a message sent to a different agent', async () => {
    const { resolveKey, sign } = await setup();
    const msg = await sign(userMessage);
    expect(await checkA2aMessage(msg, { resolveKey, now: NOW, audience: 'avow:other.example:agent:x' })).toMatchObject({ ok: false, code: 'audience_mismatch' });
  });

  it('refuses a message with no Avow objects, and reads the older metadata.avow key', async () => {
    const { resolveKey, sign } = await setup();
    expect(await checkA2aMessage(userMessage, { resolveKey, now: NOW })).toMatchObject({ ok: false, status: 401, code: 'malformed' });

    const msg = await sign(userMessage);
    const legacy = { ...userMessage, metadata: { avow: readA2aPayload(msg) } };
    expect(await checkA2aMessage(legacy, { resolveKey, now: NOW })).toMatchObject({ ok: true });
  });
});
