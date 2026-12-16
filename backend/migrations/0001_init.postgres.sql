-- CADlingua · 0001_init · CANONICAL production DDL (Postgres 14+)
-- Source of truth for the schema. The contract/test phase mirrors
-- this in SQLite (app/models.py SQLITE_DDL); keep the two in sync.
-- Requires extensions: pgcrypto (gen_random_uuid), citext.

CREATE EXTENSION IF NOT EXISTS pgcrypto;
CREATE EXTENSION IF NOT EXISTS citext;

-- tenants: one company/customer. glossary_id = that company's DeepL glossary.
CREATE TABLE IF NOT EXISTS tenants (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    name         text NOT NULL,
    glossary_id  text,
    created_at   timestamptz NOT NULL DEFAULT now()
);

-- users: identity. tier = cache of subscriptions (source of truth = billing webhook).
CREATE TABLE IF NOT EXISTS users (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    email        citext UNIQUE,                 -- NULL for anonymous free users
    tenant_id    uuid REFERENCES tenants(id),
    tier         text NOT NULL DEFAULT 'free' CHECK (tier IN ('free','paid')),
    created_at   timestamptz NOT NULL DEFAULT now()
);

-- subscriptions: billing state. provider is provider-agnostic (billing-provider decision in docs/ROADMAP.md).
CREATE TABLE IF NOT EXISTS subscriptions (
    id                  uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id             uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    provider            text NOT NULL DEFAULT 'lemonsqueezy',
    provider_sub_id     text NOT NULL,
    status              text NOT NULL,           -- active|cancelled|expired|past_due
    current_period_end  timestamptz,
    updated_at          timestamptz NOT NULL DEFAULT now(),
    UNIQUE (provider, provider_sub_id)
);

-- processed_events: webhook idempotency. The payment provider RETRIES deliveries.
CREATE TABLE IF NOT EXISTS processed_events (
    event_id     text PRIMARY KEY,
    processed_at timestamptz NOT NULL DEFAULT now()
);

-- quota_counters: daily cap. Implicit reset (the key includes day). The counter backend
-- can be swapped for Redis; the rest of the schema does not change.
CREATE TABLE IF NOT EXISTS quota_counters (
    ident        text NOT NULL,
    day          date NOT NULL,
    n            integer NOT NULL DEFAULT 0,
    PRIMARY KEY (ident, day)
);

-- Optional housekeeping (not required): DELETE FROM quota_counters WHERE day < current_date - 7;
