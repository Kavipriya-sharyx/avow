-- Avow registry schema (Postgres). Idempotent: safe to run at every start.
CREATE TABLE IF NOT EXISTS avow_cards (
  id          text PRIMARY KEY,
  domain      text NOT NULL,
  jws         text NOT NULL,
  payload     jsonb NOT NULL,
  level       text NOT NULL CHECK (level IN ('L0','L1','L2','L3')),
  numbers     text[] NOT NULL DEFAULT '{}',
  revoked     boolean NOT NULL DEFAULT false,
  updated_at  bigint NOT NULL
);
CREATE INDEX IF NOT EXISTS avow_cards_domain ON avow_cards (domain);
CREATE INDEX IF NOT EXISTS avow_cards_numbers ON avow_cards USING gin (numbers);
ALTER TABLE avow_cards ADD COLUMN IF NOT EXISTS created_at bigint;
ALTER TABLE avow_cards ADD COLUMN IF NOT EXISTS owner_key text;

CREATE TABLE IF NOT EXISTS avow_intents (
  code        text NOT NULL,
  jti         text PRIMARY KEY,
  iss         text NOT NULL,
  jws         text NOT NULL,
  payload     jsonb NOT NULL,
  expires_at  bigint NOT NULL,
  created_at  bigint NOT NULL
);
CREATE INDEX IF NOT EXISTS avow_intents_code ON avow_intents (code, expires_at DESC);
CREATE INDEX IF NOT EXISTS avow_intents_expiry ON avow_intents (expires_at);

CREATE TABLE IF NOT EXISTS avow_revocations (
  jti     text PRIMARY KEY,
  iss     text NOT NULL,
  at      bigint NOT NULL,
  reason  text
);

CREATE TABLE IF NOT EXISTS avow_log_heads (
  log   text PRIMARY KEY,
  seq   bigint NOT NULL,
  hash  text NOT NULL,
  at    bigint NOT NULL
);

CREATE TABLE IF NOT EXISTS avow_reports (
  id       bigserial PRIMARY KEY,
  target   text NOT NULL,
  reason   text NOT NULL,
  detail   text,
  at       bigint NOT NULL,
  ip_hash  text NOT NULL
);
CREATE INDEX IF NOT EXISTS avow_reports_target ON avow_reports (target);

-- Daily aggregates for the owner dashboard (page views, referrer hosts, usage counters).
-- Counts only: no IPs, no numbers, no per-person rows.
CREATE TABLE IF NOT EXISTS avow_stats_daily (
  day     date NOT NULL,
  metric  text NOT NULL,
  key     text NOT NULL,
  count   integer NOT NULL DEFAULT 0,
  PRIMARY KEY (day, metric, key)
);
