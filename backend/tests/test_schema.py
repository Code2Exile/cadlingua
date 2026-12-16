"""Schema creation + constraints. Offline, stdlib sqlite3.

Runs via pytest OR directly:  python tests/test_schema.py
"""
from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.db import get_conn, init_schema          # noqa: E402
from app.models import new_id                      # noqa: E402

EXPECTED_TABLES = {"tenants", "users", "subscriptions", "processed_events", "quota_counters"}


def _fresh():
    conn = get_conn()          # in-memory
    init_schema(conn)
    return conn


def test_all_tables_created():
    conn = _fresh()
    rows = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table'"
    ).fetchall()
    names = {r["name"] for r in rows}
    assert EXPECTED_TABLES <= names, f"missing: {EXPECTED_TABLES - names}"


def test_tier_check_constraint():
    conn = _fresh()
    # valid tier OK
    conn.execute("INSERT INTO users (id, tier) VALUES (?, 'free')", (new_id(),))
    # invalid tier rejected by CHECK
    try:
        conn.execute("INSERT INTO users (id, tier) VALUES (?, 'gold')", (new_id(),))
        conn.commit()
        raise AssertionError("expected CHECK violation for tier='gold'")
    except sqlite3.IntegrityError:
        pass


def test_processed_events_idempotency_pk():
    conn = _fresh()
    conn.execute("INSERT INTO processed_events (event_id) VALUES ('evt_1')")
    try:
        conn.execute("INSERT INTO processed_events (event_id) VALUES ('evt_1')")
        conn.commit()
        raise AssertionError("expected PK violation on duplicate event_id")
    except sqlite3.IntegrityError:
        pass


def test_quota_counters_composite_pk():
    conn = _fresh()
    conn.execute("INSERT INTO quota_counters (ident, day, n) VALUES ('u1', '2026-06-20', 1)")
    try:
        conn.execute("INSERT INTO quota_counters (ident, day, n) VALUES ('u1', '2026-06-20', 1)")
        conn.commit()
        raise AssertionError("expected composite-PK violation on (ident, day)")
    except sqlite3.IntegrityError:
        pass
    # different day is fine
    conn.execute("INSERT INTO quota_counters (ident, day, n) VALUES ('u1', '2026-06-21', 1)")


def test_email_case_insensitive_unique():
    conn = _fresh()
    conn.execute("INSERT INTO users (id, email) VALUES (?, 'A@x.com')", (new_id(),))
    try:
        conn.execute("INSERT INTO users (id, email) VALUES (?, 'a@x.com')", (new_id(),))
        conn.commit()
        raise AssertionError("expected case-insensitive UNIQUE violation on email")
    except sqlite3.IntegrityError:
        pass


if __name__ == "__main__":
    import traceback
    tests = [
        ("all tables created", test_all_tables_created),
        ("tier CHECK", test_tier_check_constraint),
        ("processed_events PK", test_processed_events_idempotency_pk),
        ("quota composite PK", test_quota_counters_composite_pk),
        ("email NOCASE unique", test_email_case_insensitive_unique),
    ]
    passed = failed = 0
    for name, fn in tests:
        try:
            fn()
            print(f"  [PASS] {name}")
            passed += 1
        except Exception as e:
            print(f"  [FAIL] {name}: {e}")
            traceback.print_exc(limit=2)
            failed += 1
    print(f"\nschema tests: {passed}/{passed+failed} passed.")
    sys.exit(0 if failed == 0 else 1)
