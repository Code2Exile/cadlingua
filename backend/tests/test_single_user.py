"""CADlingua is a tool you run yourself: no login, no accounts, no quota, no billing.

Runs directly (python backend/tests/test_single_user.py) or via run_tests.py. Offline.
"""
from __future__ import annotations

import importlib
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

DXF = ("t.dxf",
       b"0\r\nSECTION\r\n2\r\nHEADER\r\n0\r\nENDSEC\r\n0\r\nSECTION\r\n2\r\n"
       b"ENTITIES\r\n0\r\nENDSEC\r\n0\r\nEOF\r\n",
       "application/dxf")


def _app():
    os.environ.update(ENGINE_MOCK="1")
    import app.main as m
    importlib.reload(m)
    from fastapi.testclient import TestClient
    return m, TestClient(m.app, base_url="http://127.0.0.1")


def test_translate_needs_no_login_and_is_never_capped():
    _, client = _app()
    for _ in range(12):                       # the old free tier stopped at 5 a day
        r = client.post("/api/translate", files={"file": DXF})
        assert r.status_code == 200, (r.status_code, r.text)
    print("  [PASS] 12 anonymous translations in a row: no login, no 429")


def test_no_hosted_service_surface():
    m, client = _app()
    assert client.post("/api/billing/webhook", content=b"{}").status_code == 404
    health = client.get("/api/health").json()
    assert health["limits"] == {"max_upload_mb": m.settings.max_upload_mb}, health["limits"]
    csp = client.get("/api/version").headers["Content-Security-Policy"]
    assert "supabase" not in csp, csp
    assert "X-Glossary-Id" not in client.post("/api/translate", files={"file": DXF}).headers
    for gone in ("auth", "billing", "quota", "db", "models"):
        assert not (ROOT / "app" / f"{gone}.py").exists(), gone
    print("  [PASS] no webhook route, no quota in /api/health, no Supabase in the CSP, SaaS modules gone")


def test_page_says_what_was_tested():
    _, client = _app()
    page = client.get("/").text
    assert "Tested so far in demo mode only" in page and "German" in page, "the upload page must say what was tested"
    assert "alidated" not in page, "no claim of validation without a measurement"
    print("  [PASS] the upload page says what was tested (demo mode, Spanish/English to German) and claims no validation")


if __name__ == "__main__":
    import traceback
    tests = [test_translate_needs_no_login_and_is_never_capped, test_no_hosted_service_surface,
             test_page_says_what_was_tested]
    failed = 0
    for fn in tests:
        try:
            fn()
        except Exception as e:
            failed += 1
            print(f"  [FAIL] {fn.__name__}: {e}")
            traceback.print_exc(limit=3)
    print(f"\nsingle-user: {len(tests) - failed}/{len(tests)} passed.")
    sys.exit(1 if failed else 0)
