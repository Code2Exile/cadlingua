"""Rate-limit seam: free cap → 429 (+Retry-After), paid bypass,
dependency runs BEFORE the upload stream.

Runs via pytest OR directly:  python tests/test_ratelimit.py
"""
from __future__ import annotations

import importlib
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient  # noqa: E402

# Valid minimal DXF (>=64 bytes, magic-bytes-clean)
DXF = ("t.dxf",
       b"0\r\nSECTION\r\n2\r\nHEADER\r\n0\r\nENDSEC\r\n0\r\nSECTION\r\n2\r\n"
       b"ENTITIES\r\n0\r\nENDSEC\r\n0\r\nEOF\r\n",
       "application/dxf")


def _fresh_app(**env):
    """Rebuild app.main with the given env (fresh settings + fresh in-memory DB)."""
    for k, v in env.items():
        os.environ[k] = str(v)
    import app.main as m
    importlib.reload(m)
    return m


def test_free_cap_blocks_and_sends_retry_after():
    m = _fresh_app(ENGINE_MOCK="1", DEV_TIER="free", FREE_DAILY_LIMIT="3")
    c = TestClient(m.app)
    for i in range(3):
        r = c.post("/api/translate", files={"file": DXF})
        assert r.status_code == 200, f"req {i+1}: {r.status_code} {r.text}"
    r = c.post("/api/translate", files={"file": DXF})
    assert r.status_code == 429
    assert r.headers.get("Retry-After") is not None, "Retry-After missing on 429"
    assert r.headers.get("X-RateLimit-Remaining") == "0"
    assert r.json()["error"] == "Daily free limit reached."


def test_paid_bypasses_cap():
    m = _fresh_app(ENGINE_MOCK="1", DEV_TIER="paid", FREE_DAILY_LIMIT="3")
    c = TestClient(m.app)
    for i in range(8):
        r = c.post("/api/translate", files={"file": DXF})
        assert r.status_code == 200, f"paid req {i+1} should pass, got {r.status_code}"


def test_quota_runs_before_stream():
    """On a rejected (capped) request, the handler body never runs → no tempdir."""
    m = _fresh_app(ENGINE_MOCK="1", DEV_TIER="free", FREE_DAILY_LIMIT="1")
    c = TestClient(m.app)
    # first request consumes the single allowance (mkdtemp called once)
    assert c.post("/api/translate", files={"file": DXF}).status_code == 200

    calls = {"n": 0}
    orig = m.tempfile.mkdtemp

    def spy(*a, **k):
        calls["n"] += 1
        return orig(*a, **k)

    m.tempfile.mkdtemp = spy
    try:
        r = c.post("/api/translate", files={"file": DXF})
        assert r.status_code == 429
        assert calls["n"] == 0, "tempdir created on a capped request — quota ran AFTER stream"
    finally:
        m.tempfile.mkdtemp = orig


if __name__ == "__main__":
    import traceback
    tests = [
        ("free cap -> 429 + Retry-After", test_free_cap_blocks_and_sends_retry_after),
        ("paid bypass", test_paid_bypasses_cap),
        ("quota before stream", test_quota_runs_before_stream),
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
    print(f"\nrate-limit tests: {passed}/{passed+failed} passed.")
    sys.exit(0 if failed == 0 else 1)
