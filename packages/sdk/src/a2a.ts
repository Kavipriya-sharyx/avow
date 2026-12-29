/**
 * Avow over A2A 1.0 (Agent2Agent), proposal AP-0003.
 *
 * A2A carries the messages; Avow objects ride in A2A's extension points:
 * - the A2A agent card declares the Avow extension in `capabilities.extensions`;
 * - a message lists the extension URI in `extensions` and carries the Envelope,
 *   Intent and Grants in `metadata[A2A_EXTENSION_URI]`;
 * - a reply (Message or Task) carries the Receipt in `metadata[A2A_EXTENSION_URI]`.
 *
 * The envelope's `body_hash` covers {messageId, parts} as canonical JSON, so the
 * check survives A2A servers that re-serialise or reorder JSON.
 */
import { checkAction, type CheckActionInput, type CheckActionResult } from './check.js';
import { hash } from './hash.js';
import { canonicalJson } from './tools.js';

/** The A2A extension URI for Avow. Its page documents this binding. */
export const A2A_EXTENSION_URI = 'https://avowprotocol.dev/ext/a2a/v1';

/** A2A 1.0 AgentExtension (capabilities.extensions[]). */
export interface A2aAgentExtension {
  uri: string;
  description?: string;
  required?: boolean;
  params?: Record<string, unknown>;
}

/** What an A2A agent card says about its Avow identity. */
export interface AvowA2aParams {
  /** The agent's Avow ID, e.g. avow:hospital.example:agent:frontdesk. */
  id: string;
  /** Where its Avow Card (JWS) can be fetched. */
  card: string;
  /** Optional pin: hash of the Card JWS (sha256:…). */
  card_hash?: string;
}

/** The Avow objects carried in an A2A message's metadata. */
export interface AvowA2aPayload {
  envelope?: string;
  intent?: string;
  /** Grant JWSs, leaf first. */
  grants?: string[];
  /** The sender's Card JWS, so the receiver need not fetch it. */
  card?: string;
  /** On replies: the Receipt JWS for the action. */
  receipt?: string;
}

type Json = Record<string, unknown>;
/** An A2A object after Avow was attached. */
export type WithAvow<T> = T & { metadata: Json; extensions?: string[] };

/** Builds the AgentExtension entry to add to an A2A agent card's capabilities.extensions. */
export function a2aAgentExtension(params: AvowA2aParams, description = 'Avow: signed identity, permission and receipts for this agent'): A2aAgentExtension {
  // Data-only extension: A2A advises not to mark these as required.
  return { uri: A2A_EXTENSION_URI, description, required: false, params: { ...params } };
}

/** Returns a copy of an A2A agent card with the Avow extension added (or replaced). */
export function withA2aExtension<T extends Json>(agentCard: T, params: AvowA2aParams, description?: string): T {
  const caps = (agentCard.capabilities as Json | undefined) ?? {};
  const others = ((caps.extensions as A2aAgentExtension[] | undefined) ?? []).filter((e) => e?.uri !== A2A_EXTENSION_URI);
  return { ...agentCard, capabilities: { ...caps, extensions: [...others, a2aAgentExtension(params, description)] } };
}

/** Finds the Avow extension in an A2A agent card; null when the agent does not declare one. */
export function findA2aExtension(agentCard: Json): AvowA2aParams | null {
  const exts = ((agentCard.capabilities as Json | undefined)?.extensions as A2aAgentExtension[] | undefined) ?? [];
  const ext = Array.isArray(exts) ? exts.find((e) => e && e.uri === A2A_EXTENSION_URI) : undefined;
  const p = ext?.params as Partial<AvowA2aParams> | undefined;
  if (!p || typeof p.id !== 'string' || typeof p.card !== 'string') return null;
  return { id: p.id, card: p.card, ...(typeof p.card_hash === 'string' ? { card_hash: p.card_hash } : {}) };
}

/** The bytes an envelope's body_hash covers for an A2A message: canonical JSON of {messageId, parts}. */
export function a2aMessageBody(message: Json): string {
  if (typeof message.messageId !== 'string' || !message.messageId) throw new TypeError('A2A message needs a messageId');
  if (!Array.isArray(message.parts)) throw new TypeError('A2A message needs parts');
  return canonicalJson({ messageId: message.messageId, parts: message.parts });
}

/** Hash to pass as the envelope body: `createEnvelope({ body: a2aMessageBody(message), … })` gives the same. */
export async function a2aMessageBodyHash(message: Json): Promise<string> {
  return hash(a2aMessageBody(message));
}

function withPayload<T extends Json>(obj: T, payload: AvowA2aPayload, listExtension: boolean): WithAvow<T> {
  const meta = (obj.metadata as Json | undefined) ?? {};
  const current = (meta[A2A_EXTENSION_URI] as AvowA2aPayload | undefined) ?? {};
  const out: Json = { ...obj, metadata: { ...meta, [A2A_EXTENSION_URI]: { ...current, ...payload } } };
  if (listExtension) {
    const exts = Array.isArray(obj.extensions) ? (obj.extensions as string[]) : [];
    out.extensions = exts.includes(A2A_EXTENSION_URI) ? exts : [...exts, A2A_EXTENSION_URI];
  }
  return out as WithAvow<T>;
}

/** Returns a copy of an A2A message carrying the Avow objects, with the extension listed in `extensions`. */
export function attachToA2aMessage<T extends Json>(message: T, payload: AvowA2aPayload): WithAvow<T> {
  return withPayload(message, payload, true);
}

/**
 * Returns a copy of an A2A reply carrying the receipt. Pass a Message (the extension is
 * listed in `extensions`) or a Task (A2A Tasks have only `metadata`).
 */
export function attachA2aReceipt<T extends Json>(reply: T, receipt: string): WithAvow<T> {
  return withPayload(reply, { receipt }, 'messageId' in reply);
}

/**
 * Reads the Avow objects from an A2A message, task or artifact. Also accepts the older
 * `metadata.avow` key from Avow Core 0.2 §9.5. Null when nothing is there.
 */
export function readA2aPayload(obj: Json): AvowA2aPayload | null {
  const meta = obj.metadata as Json | undefined;
  const p = (meta?.[A2A_EXTENSION_URI] ?? meta?.avow) as AvowA2aPayload | undefined;
  return p && typeof p === 'object' ? p : null;
}

/**
 * Checks an incoming A2A message with checkAction: the Avow objects come from its metadata,
 * the body from {messageId, parts}. `card` is needed when the message does not carry one.
 *
 * Pass a `resolveKey` for the sender's DOMAIN keys (wellKnownResolver, or staticResolver of
 * keys you trust). Do not build it from the card in the message: checkAction verifies that
 * card against the domain keys first and only then uses the agent key inside it.
 */
export async function checkA2aMessage(
  message: Json,
  opts: Omit<CheckActionInput, 'envelope' | 'intent' | 'grants' | 'card' | 'body'> & { card?: string },
): Promise<CheckActionResult> {
  const p = readA2aPayload(message);
  const card = p?.card ?? opts.card;
  if (!p?.envelope || !p.intent || !Array.isArray(p.grants) || p.grants.length === 0 || !card) {
    return { ok: false, status: 401, code: 'malformed', reason: 'the A2A message carries no complete Avow envelope, intent, grants and card' };
  }
  let body: string;
  try {
    body = a2aMessageBody(message);
  } catch (e) {
    return { ok: false, status: 401, code: 'malformed', reason: (e as Error).message };
  }
  const { card: _c, ...rest } = opts;
  return checkAction({ ...rest, envelope: p.envelope, intent: p.intent, grants: p.grants, card, body });
}
