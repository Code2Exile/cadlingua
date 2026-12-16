"""Daily quota counter.

THE single surface that swaps Postgres <-> Redis. The counter NEVER
lives in process memory.

Contract phase: sqlite, atomic via `INSERT ... ON CONFLICT ... DO UPDATE ... RETURNING`.
Production (Postgres): same SQL, RETURNING native, via asyncpg.
Redis swap (decision B alt): body becomes INCR + EXPIRE 86400; signature unchanged.

Reset is implicit: the key includes `day`, so a new day starts a fresh row. No cron.
"""
from __future__ import annotations

import datetime as _dt
import sqlite3


def _day_str(day) -> str:
    return day.isoformat() if hasattr(day, "isoformat") else str(day)


def incr(conn: sqlite3.Connection, ident: str, day) -> int:
    """Atomically increment (ident, day) and return the post-increment count."""
    d = _day_str(day)
    try:
        cur = conn.execute(
            "INSERT INTO quota_counters (ident, day, n) VALUES (?, ?, 1) "
            "ON CONFLICT(ident, day) DO UPDATE SET n = n + 1 "
            "RETURNING n",
            (ident, d),
        )
        n = cur.fetchone()[0]
    except sqlite3.OperationalError:
        # Fallback for sqlite < 3.35 (no RETURNING): upsert then read, same txn.
        conn.execute(
            "INSERT INTO quota_counters (ident, day, n) VALUES (?, ?, 1) "
            "ON CONFLICT(ident, day) DO UPDATE SET n = n + 1",
            (ident, d),
        )
        n = conn.execute(
            "SELECT n FROM quota_counters WHERE ident = ? AND day = ?", (ident, d)
        ).fetchone()[0]
    conn.commit()
    return n


def today_utc() -> _dt.date:
    return _dt.datetime.now(_dt.timezone.utc).date()
