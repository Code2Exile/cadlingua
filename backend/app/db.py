"""DB connection helper.

Contract/test phase: stdlib sqlite3 (no install). Production target: Postgres via
asyncpg. The Postgres path is intentionally NOT implemented here — it's
the deploy phase; raising keeps "build on smoke" honest rather than faking it.
"""
from __future__ import annotations

import sqlite3

from .models import SQLITE_DDL


def get_conn(database_url: str = "", path: str = ":memory:") -> sqlite3.Connection:
    """Return a sqlite3 connection for the contract/test phase.

    database_url:
      ""                      -> sqlite at `path` (default in-memory)
      "sqlite:///some/file"   -> sqlite file
      "postgres://..."        -> NotImplementedError (deploy phase, asyncpg)
    """
    if database_url.startswith("sqlite:///"):
        path = database_url[len("sqlite:///"):]
    elif database_url and not database_url.startswith("sqlite"):
        raise NotImplementedError(
            "Postgres backend is the production target but not wired in the "
            "contract phase. Use asyncpg at deploy time; tests run on sqlite."
        )
    # check_same_thread=False: FastAPI runs handlers/threadpool across threads; the
    # contract phase shares one sqlite connection on app.state. busy_timeout serializes
    # concurrent writers so the counter stays atomic.
    conn = sqlite3.connect(path, timeout=5.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=5000")
    return conn


def init_schema(conn: sqlite3.Connection) -> None:
    """Create all tables (idempotent). Mirrors migrations/0001_init.postgres.sql."""
    for stmt in SQLITE_DDL:
        conn.execute(stmt)
    conn.commit()
