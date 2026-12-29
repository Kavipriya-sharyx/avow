import { readFileSync } from 'node:fs';
import { generateKeyPair, isFetchableDomain, publicJwkOf, wellKnownResolver } from '@avowprotocol/sdk';
import { buildRegistry } from './app.js';
import { publicFetch } from './public-fetch.js';
import { memoryStore, type Store } from './store.js';

const env = process.env;
const port = Number(env.PORT ?? 8787);
const host = env.HOST ?? '0.0.0.0';
const publicUrl = (env.PUBLIC_URL ?? `http://localhost:${port}`).replace(/\/$/, '');
// Where the verify page lives, for verify links. Same as PUBLIC_URL in production (one domain);
// locally the website runs on its own port, e.g. VERIFY_URL=http://localhost:4321.
const verifyUrl = (env.VERIFY_URL ?? publicUrl).replace(/\/$/, '');
const salt = env.AVOW_SALT ?? '';
if (env.NODE_ENV === 'production' && salt.length < 32) {
  console.error('AVOW_SALT must be set to a random secret of at least 32 characters in production.');
  process.exit(1);
}

const adminTokenSha256 = (env.ADMIN_TOKEN_SHA256 ?? '').trim().toLowerCase();
if (adminTokenSha256 && !/^[0-9a-f]{64}$/.test(adminTokenSha256)) console.warn('ADMIN_TOKEN_SHA256 must be 64 hex characters (sha256 of the token): the admin dashboard is off.');

const store: Store = env.DATABASE_URL ? await (await import('./pg-store.js')).pgStore(env.DATABASE_URL) : memoryStore();
if (!env.DATABASE_URL) console.warn('No DATABASE_URL: using the in-memory store (data is lost on restart).');

// The registry's own signing key (for level attestations). A fresh one per start in development.
const key = env.REGISTRY_KEY_FILE ? JSON.parse(readFileSync(env.REGISTRY_KEY_FILE, 'utf8')) : (await generateKeyPair()).privateJwk;
const jwks = { keys: [publicJwkOf(key)] };

const fetchRevocations = async (domain: string) => {
  if (!isFetchableDomain(domain)) throw new Error(`${domain} is not a public DNS name`);
  const res = await publicFetch(`https://${domain}/.well-known/avow/revoked.json`, { signal: AbortSignal.timeout(8000) });
  if (!res.ok) throw new Error(`${domain} answered ${res.status}`);
  const body = (await res.json()) as { revoked?: { jti: string; at?: number; reason?: string }[] };
  return Array.isArray(body.revoked) ? body.revoked : [];
};

const app = buildRegistry({
  store, resolveKey: wellKnownResolver(publicFetch, { cacheSeconds: 300 }), fetchRevocations, publicUrl, verifyUrl, salt: salt || 'dev-salt-not-for-production', jwks, adminTokenSha256: adminTokenSha256 || undefined,
  corsOrigins: (env.CORS_ORIGINS ?? [...new Set([publicUrl, verifyUrl])].join(',')).split(',').map((s) => s.trim()).filter(Boolean), logger: env.LOG !== 'off',
});

// Intents are kept 90 days after they expire, then deleted.
setInterval(() => { store.purgeIntents(Math.floor(Date.now() / 1000) - 90 * 86400).catch(() => undefined); }, 3600_000).unref();

await app.listen({ port, host });
console.log(`Avow registry on ${host}:${port} (public URL ${publicUrl}, verify links ${verifyUrl}/v/…)`);
