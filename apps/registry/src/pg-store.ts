import { readFileSync } from 'node:fs';
import pg from 'pg';
import type { AdminOverview, CardRecord, IntentRecord, Level, Store } from './store.js';

const SCHEMA = readFileSync(new URL('../src/schema.sql', import.meta.url), 'utf8');

const card = (r: any): CardRecord => ({ id: r.id, domain: r.domain, jws: r.jws, payload: r.payload, level: r.level, numbers: r.numbers, revoked: r.revoked, updatedAt: Number(r.updated_at), createdAt: Number(r.created_at ?? r.updated_at), ownerKey: r.owner_key ?? null });
const intent = (r: any): IntentRecord => ({ code: r.code, jti: r.jti, iss: r.iss, jws: r.jws, payload: r.payload, expiresAt: Number(r.expires_at), createdAt: Number(r.created_at), lookups: Number(r.lookups ?? 0), reports: Number(r.reports ?? 0) });

/** Postgres store. Creates its tables on start. */
export async function pgStore(url: string): Promise<Store & { close(): Promise<void> }> {
  const pool = new pg.Pool({ connectionString: url, max: 10 });
  await pool.query(SCHEMA);
  const q = (sql: string, args: unknown[] = []) => pool.query(sql, args);
  return {
    async putCard(c) {
      await q(`INSERT INTO avow_cards (id, domain, jws, payload, level, numbers, revoked, updated_at, created_at, owner_key) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10)
               ON CONFLICT (id) DO UPDATE SET created_at = COALESCE(avow_cards.created_at, EXCLUDED.created_at), domain = EXCLUDED.domain, jws = EXCLUDED.jws, payload = EXCLUDED.payload,
                 level = CASE WHEN avow_cards.level IN ('L2','L3') AND EXCLUDED.level = 'L1' THEN avow_cards.level ELSE EXCLUDED.level END,
                 numbers = EXCLUDED.numbers, revoked = EXCLUDED.revoked, updated_at = EXCLUDED.updated_at, owner_key = EXCLUDED.owner_key`,
        [c.id, c.domain, c.jws, c.payload, c.level, c.numbers, c.revoked, c.updatedAt, c.createdAt ?? c.updatedAt, c.ownerKey ?? null]);
    },
    async getCard(id) { const r = await q('SELECT * FROM avow_cards WHERE id = $1', [id]); return r.rows[0] ? card(r.rows[0]) : null; },
    async findCards({ domain, number, limit }) {
      const r = await q(`SELECT * FROM avow_cards WHERE ($1::text IS NULL OR domain = $1) AND ($2::text IS NULL OR $2 = ANY(numbers)) ORDER BY updated_at DESC LIMIT $3`, [domain ?? null, number ?? null, limit]);
      return r.rows.map(card);
    },
    async setCardRevoked(id, revoked) { await q('UPDATE avow_cards SET revoked = $2 WHERE id = $1', [id, revoked]); },
    async putIntent(i) {
      const taken = await q('SELECT 1 FROM avow_intents WHERE code = $1 AND expires_at > $2', [i.code, i.createdAt]);
      if (taken.rows[0]) return false;
      await q(`INSERT INTO avow_intents (code, jti, iss, jws, payload, expires_at, created_at) VALUES ($1,$2,$3,$4,$5,$6,$7) ON CONFLICT (jti) DO NOTHING`,
        [i.code, i.jti, i.iss, i.jws, i.payload, i.expiresAt, i.createdAt]);
      return true;
    },
    async getIntentByCode(code, now) {
      const r = await q('SELECT * FROM avow_intents WHERE code = $1 AND expires_at + 7776000 > $2 ORDER BY expires_at DESC LIMIT 1', [code, now]);
      return r.rows[0] ? intent(r.rows[0]) : null;
    },
    async getIntentByJti(jti) { const r = await q('SELECT * FROM avow_intents WHERE jti = $1', [jti]); return r.rows[0] ? intent(r.rows[0]) : null; },
    async purgeIntents(before) { const r = await q('DELETE FROM avow_intents WHERE expires_at < $1', [before]); return r.rowCount ?? 0; },
    async listIntents(iss, limit, before) {
      const r = await q('SELECT * FROM avow_intents WHERE iss = $1 AND ($2::bigint IS NULL OR created_at < $2) ORDER BY created_at DESC, jti DESC LIMIT $3', [iss, before ?? null, limit]);
      return r.rows.map(intent);
    },
    async countIntent(jti, field) {
      await q(field === 'lookups' ? 'UPDATE avow_intents SET lookups = lookups + 1 WHERE jti = $1' : 'UPDATE avow_intents SET reports = reports + 1 WHERE jti = $1', [jti]);
    },
    async revoke(rv) { await q('INSERT INTO avow_revocations (jti, iss, at, reason) VALUES ($1,$2,$3,$4) ON CONFLICT (iss, jti) DO NOTHING', [rv.jti, rv.iss, rv.at, rv.reason]); },
    async isRevoked(jti, iss) { const r = await q('SELECT * FROM avow_revocations WHERE jti = $1 AND iss = $2', [jti, iss]); return r.rows[0] ? { jti: r.rows[0].jti, iss: r.rows[0].iss, at: Number(r.rows[0].at), reason: r.rows[0].reason } : null; },
    async putLogHead(h) {
      const r = await q(`INSERT INTO avow_log_heads (log, seq, hash, at) VALUES ($1,$2,$3,$4)
                         ON CONFLICT (log) DO UPDATE SET seq = EXCLUDED.seq, hash = EXCLUDED.hash, at = EXCLUDED.at WHERE avow_log_heads.seq < EXCLUDED.seq RETURNING log`,
        [h.log, h.seq, h.hash, h.at]);
      return r.rows[0] ? { ok: true } : { ok: false, reason: 'log head must move forward' };
    },
    async getLogHead(log) { const r = await q('SELECT * FROM avow_log_heads WHERE log = $1', [log]); return r.rows[0] ? { log: r.rows[0].log, seq: Number(r.rows[0].seq), hash: r.rows[0].hash, at: Number(r.rows[0].at) } : null; },
    async addReport(r) { await q('INSERT INTO avow_reports (target, reason, detail, at, ip_hash) VALUES ($1,$2,$3,$4,$5)', [r.target, r.reason, r.detail, r.at, r.ipHash]); },
    async countReports(target) { const r = await q('SELECT count(*)::int AS n FROM avow_reports WHERE target = $1', [target]); return r.rows[0].n; },
    async bump(metric, key, day) {
      await q(`INSERT INTO avow_stats_daily (day, metric, key, count) VALUES ($1::date, $2, $3, 1)
               ON CONFLICT (day, metric, key) DO UPDATE SET count = avow_stats_daily.count + 1`, [day, metric.slice(0, 64), key.slice(0, 200)]);
    },
    async stats(fromDay) {
      const r = await q(`SELECT to_char(day, 'YYYY-MM-DD') AS day, metric, key, count FROM avow_stats_daily WHERE day >= $1::date`, [fromDay]);
      return r.rows.map((x) => ({ day: x.day, metric: x.metric, key: x.key, count: Number(x.count) }));
    },
    async adminOverview(now, limit = 20): Promise<AdminOverview> {
      const [levels, intents, reports, domains, newest, newestReports] = await Promise.all([
        q('SELECT level, revoked, count(*)::int AS n FROM avow_cards GROUP BY level, revoked'),
        q('SELECT count(*)::int AS n FROM avow_intents WHERE expires_at > $1', [now]),
        q('SELECT count(*)::int AS n FROM avow_reports'),
        q('SELECT domain AS key, count(*)::int AS count FROM avow_cards GROUP BY domain ORDER BY count DESC, domain LIMIT $1', [limit]),
        q(`SELECT id, payload->>'name' AS name, domain, level, revoked, COALESCE(created_at, updated_at) AS created FROM avow_cards
           ORDER BY COALESCE(created_at, updated_at) DESC LIMIT $1`, [limit]),
        q('SELECT reason, target, at FROM avow_reports ORDER BY at DESC, id DESC LIMIT $1', [limit]),
      ]);
      const cardsByLevel: Record<Level, number> = { L0: 0, L1: 0, L2: 0, L3: 0 };
      let cardsTotal = 0, cardsRevoked = 0;
      for (const r of levels.rows) { cardsByLevel[r.level as Level] += r.n; cardsTotal += r.n; if (r.revoked) cardsRevoked += r.n; }
      return {
        cardsByLevel, cardsTotal, cardsRevoked, activeIntents: intents.rows[0].n, reportsTotal: reports.rows[0].n,
        topDomains: domains.rows.map((r) => ({ key: r.key, count: r.count })),
        newestCards: newest.rows.map((r) => ({ id: r.id, name: r.name, operator: r.domain, level: r.level, revoked: r.revoked, created: Number(r.created) })),
        newestReports: newestReports.rows.map((r) => ({ reason: r.reason, target: r.target, created: Number(r.at) })),
      };
    },
    async close() { await pool.end(); },
  };
}
