/**
 * Signed requests to the registry: how an agent's owner proves it may read private data
 * (its code history). The request is a compact JWS signed with the agent's own key, the
 * same key that signs its intents, sent as `Authorization: Avow <jws>`.
 *
 *   header  { "alg": "EdDSA", "typ": "avow-request+jwt", "kid": "<agent key id>", "iss": "<agent id>" }
 *   payload { "iss": "<agent id>", "aud": "<registry public URL>", "iat": <now>, "exp": <now + up to 300>, "jti": "<random>" }
 *
 * It lives at most 5 minutes and is accepted once (no replay).
 */
import { compactVerify, decodeProtectedHeader, errors as joseErrors, importJWK } from 'jose';
import type { KeyResolver } from '@avowprotocol/sdk';

export const REQUEST_TYP = 'avow-request+jwt';
export const MAX_REQUEST_SECONDS = 300;
const SKEW = 60;

export type RequestCheck = { ok: true; iss: string } | { ok: false; error: string; detail: string };

/** Remembers request ids until they expire, so a captured request cannot be sent again. */
export function replayGuard(maxEntries = 50_000) {
  const seen = new Map<string, number>();
  return (jti: string, exp: number, now: number): boolean => {
    if (seen.size > maxEntries / 2) for (const [k, e] of seen) if (e < now) seen.delete(k);
    if (seen.has(jti) || seen.size >= maxEntries) return false;
    seen.set(jti, exp);
    return true;
  };
}

export async function verifyRequest(
  authorization: string | undefined,
  o: { resolveKey: KeyResolver; audience: string; now: number; fresh: (jti: string, exp: number, now: number) => boolean },
): Promise<RequestCheck> {
  const fail = (error: string, detail: string): RequestCheck => ({ ok: false, error, detail });
  const m = /^Avow\s+(\S+)$/.exec(authorization?.trim() ?? '');
  if (!m) return fail('unauthorized', 'send "Authorization: Avow <request JWS signed with the agent key>"');
  const jws = m[1];
  let header: Record<string, unknown>;
  try { header = decodeProtectedHeader(jws) as Record<string, unknown>; } catch { return fail('malformed', 'the request is not a JWS'); }
  if (header.alg !== 'EdDSA' || header.typ !== REQUEST_TYP) return fail('bad_typ', `alg must be EdDSA and typ ${REQUEST_TYP}`);
  const iss = header.iss, kid = header.kid;
  if (typeof iss !== 'string' || typeof kid !== 'string') return fail('malformed', 'the request header needs iss and kid');
  const jwk = await o.resolveKey(iss, kid).catch(() => null);
  if (!jwk) return fail('unknown_key', `no key "${kid}" for ${iss}: is the Agent Card registered?`);
  let payload: Record<string, unknown>;
  try {
    const r = await compactVerify(jws, await importJWK(jwk as never, 'EdDSA'), { algorithms: ['EdDSA'] });
    payload = JSON.parse(new TextDecoder().decode(r.payload)) as Record<string, unknown>;
  } catch (e) {
    return fail(e instanceof joseErrors.JWSSignatureVerificationFailed ? 'bad_signature' : 'malformed', 'the request signature did not verify');
  }
  const { iat, exp, jti, aud } = payload;
  if (payload.iss !== iss) return fail('iss_mismatch', 'header and payload iss differ');
  if (aud !== o.audience) return fail('bad_audience', `aud must be ${o.audience}`);
  if (typeof iat !== 'number' || typeof exp !== 'number' || typeof jti !== 'string' || jti.length < 8 || jti.length > 128) return fail('malformed', 'the request needs iat, exp and jti');
  if (exp <= o.now) return fail('expired', 'the request has expired: sign a new one');
  if (iat > o.now + SKEW || exp - iat > MAX_REQUEST_SECONDS) return fail('bad_time', `a request may live at most ${MAX_REQUEST_SECONDS} seconds`);
  if (!o.fresh(`${iss}|${jti}`, exp, o.now)) return fail('replayed', 'this request was already used: sign a new one');
  return { ok: true, iss };
}
