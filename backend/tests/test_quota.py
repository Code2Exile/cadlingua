"""Counter atomicity + daily rollover. Offline, stdlib sqlite3.

Runs via pytest OR directly:  python tests/test_quota.py
"""
from __future__ import annotations

import datetime as dt
import sys
import tempfile
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.db import get_conn, init_schema     # noqa: E402
from app.quota import incr                    # noqa: E402

DAY = dt.date(2026, 6, 20)


def _tmpfile_db():
    path = str(Path(tempfile.mkdtemp(prefix="quota_test_")) / "q.db")
    setup = get_conn(path=path)
    init_schema(setup)
    setup.close()
    return path


def test_incr_sequential():
    path = _tmpfile_db()
    conn = get_conn(path=path)
    assert incr(conn, "u1", DAY) == 1
    assert incr(conn, "u1", DAY) == 2
    assert incr(conn, "u1", DAY) == 3


def test_incr_atomic_under_concurrency():
    """10 threads, each one incr on the SAME (ident, day) via its own connection.
    Atomicity => the 10 returned values are exactly {1..10} (no duplicates like {1,1})."""
    path = _tmpfile_db()
    results = []
    lock = threading.Lock()

    def worker():
        conn = get_conn(path=path)
        try:
            n = incr(conn, "shared", DAY)
            with lock:
                results.append(n)
        finally:
            conn.close()

    threads = [threading.Thread(target=worker) for _ in range(10)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert sorted(results) == list(range(1, 11)), \
        f"non-atomic: expected 1..10, got {sorted(results)}"
    # final stored value is 10
    conn = get_conn(path=path)
    final = conn.execute(
        "SELECT n FROM quota_counters WHERE ident='shared' AND day=?",
        (DAY.isoformat(),)
    ).fetchone()[0]
    assert final == 10


def test_daily_rollover_resets():
    path = _tmpfile_db()
    conn = get_conn(path=path)
    incr(conn, "u2", DAY)
    incr(conn, "u2", DAY)          # n=2 today
    n_next = incr(conn, "u2", DAY + dt.timedelta(days=1))
    assert n_next == 1, f"new day must reset, got {n_next}"


if __name__ == "__main__":
    import traceback
    tests = [
        ("incr sequential", test_incr_sequential),
        ("incr atomic under concurrency", test_incr_atomic_under_concurrency),
        ("daily rollover resets", test_daily_rollover_resets),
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
    print(f"\nquota tests: {passed}/{passed+failed} passed.")
    sys.exit(0 if failed == 0 else 1)
