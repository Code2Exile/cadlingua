"""Schema definitions.

Production DDL = migrations/0001_init.postgres.sql (canonical, Postgres).
This module holds the SQLite mirror used by the contract/test phase + light row
helpers. Keep SQLITE_DDL in sync with the .sql file (same 5 tables, constraints).
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass

# Table names (single source for queries)
TENANTS = "tenants"
USERS = "users"
SUBSCRIPTIONS = "subscriptions"
PROCESSED_EVENTS = "processed_events"
QUOTA_COUNTERS = "quota_counters"

# SQLite dialect of the canonical Postgres DDL:
#  - uuid           -> TEXT (id generated in app, see new_id())
#  - citext         -> TEXT COLLATE NOCASE (case-insensitive email uniqueness)
#  - timestamptz    -> TEXT default datetime('now')
#  - date           -> TEXT (ISO date 'YYYY-MM-DD')
#  - CHECK/UNIQUE/PK -> identical semantics
SQLITE_DDL = [
    """
    CREATE TABLE IF NOT EXISTS tenants (
        id          TEXT PRIMARY KEY,
        name        TEXT NOT NULL,
        glossary_id TEXT,
        created_at  TEXT NOT NULL DEFAULT (datetime('now'))
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS users (
        id         TEXT PRIMARY KEY,
        email      TEXT COLLATE NOCASE UNIQUE,
        tenant_id  TEXT REFERENCES tenants(id),
        tier       TEXT NOT NULL DEFAULT 'free' CHECK (tier IN ('free','paid')),
        created_at TEXT NOT NULL DEFAULT (datetime('now'))
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS subscriptions (
        id                 TEXT PRIMARY KEY,
        user_id            TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        provider           TEXT NOT NULL DEFAULT 'lemonsqueezy',
        provider_sub_id    TEXT NOT NULL,
        status             TEXT NOT NULL,
        current_period_end TEXT,
        updated_at         TEXT NOT NULL DEFAULT (datetime('now')),
        UNIQUE (provider, provider_sub_id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS processed_events (
        event_id     TEXT PRIMARY KEY,
        processed_at TEXT NOT NULL DEFAULT (datetime('now'))
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS quota_counters (
        ident TEXT NOT NULL,
        day   TEXT NOT NULL,
        n     INTEGER NOT NULL DEFAULT 0,
        PRIMARY KEY (ident, day)
    )
    """,
]


def new_id() -> str:
    """uuid4 hex — app-side id generation (sqlite has no gen_random_uuid)."""
    return uuid.uuid4().hex


@dataclass
class UserRow:
    id: str
    email: str | None
    tenant_id: str | None
    tier: str
