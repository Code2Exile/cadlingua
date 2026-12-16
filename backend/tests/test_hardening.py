"""Hardening: magic-bytes, CSP/HSTS, request-id sanitize.

Runs via pytest OR directly:  python tests/test_hardening.py
"""
from __future__ import annotations

import importlib
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient  # noqa: E402

VALID_DXF = ("t.dxf",
             b"0\r\nSECTION\r\n2\r\nHEADER\r\n0\r\nENDSEC\r\n0\r\nSECTION\r\n2\r\n"
             b"ENTITIES\r\n0\r\nENDSEC\r\n0\r\nEOF\r\n",
             "application/dxf")
JUNK_DXF = ("t.dxf",
            b"this is definitely not a dxf file, just random text padded well past "
            b"sixty four bytes so length is not the reason it is rejected.",
            "application/dxf")


def _client(**env):
    env.setdefault("ENGINE_MOCK", "1")
    for k, v in env.items():
        os.environ[k] = str(v)
    import app.main as m
    importlib.reload(m)
    return m, TestClient(m.app, base_url="http://127.0.0.1")


def test_magic_bytes_rejects_junk_before_engine():
    m, c = _client()
    calls = {"n": 0}
    orig = m.tempfile.mkdtemp

    def spy(*a, **k):
        calls["n"] += 1
        return orig(*a, **k)

    m.tempfile.mkdtemp = spy
    try:
        r = c.post("/api/translate", files={"file": JUNK_DXF})
        assert r.status_code == 415, f"junk should be 415, got {r.status_code}"
        assert calls["n"] == 0, "tempdir created for junk — magic-bytes ran AFTER alloc"
    finally:
        m.tempfile.mkdtemp = orig


def test_valid_dxf_passes_magic_bytes():
    m, c = _client()
    r = c.post("/api/translate", files={"file": VALID_DXF})
    assert r.status_code == 200, r.text


def test_csp_and_hsts_present():
    m, c = _client()
    r = c.get("/api/health")
    assert r.headers.get("Content-Security-Policy"), "CSP missing"
    assert r.headers.get("Strict-Transport-Security"), "HSTS missing"


def test_request_id_sanitized():
    m, c = _client()
    # invalid incoming id (spaces + '!') → must be regenerated, not echoed
    r = c.get("/api/health", headers={"X-Request-ID": "bad id with spaces!"})
    rid = r.headers.get("X-Request-ID", "")
    assert rid != "bad id with spaces!", "malicious request-id echoed back"
    assert re.fullmatch(r"[A-Za-z0-9-]{8,64}", rid), f"request-id not clean: {rid!r}"


def test_valid_request_id_passes_through():
    m, c = _client()
    r = c.get("/api/health", headers={"X-Request-ID": "abc12345-OK"})
    assert r.headers.get("X-Request-ID") == "abc12345-OK"


def test_engine_error_hides_internals():
    m, c = _client()

    def boom(*args, **kwargs):
        raise RuntimeError("C:/secret/place leaked-detail")
    saved = m._run_translation
    m._run_translation = boom
    try:
        r = c.post("/api/translate", files={"file": VALID_DXF})
    finally:
        m._run_translation = saved
    assert r.status_code == 500, r.status_code
    assert "secret" not in r.text and "leaked-detail" not in r.text, r.text
    assert r.json()["request_id"] in r.json()["error"], r.json()
    print("  [INFO] engine failure: generic message with the request id, no internals")


def test_unhandled_500_carries_security_headers():
    from fastapi.testclient import TestClient as TC
    m, _ = _client()

    @m.app.get("/__boom")
    async def _boom():
        raise RuntimeError("unhandled detail")
    r = TC(m.app, raise_server_exceptions=False).get("/__boom")
    assert r.status_code == 500, r.status_code
    assert "unhandled detail" not in r.text
    for h in ("Content-Security-Policy", "Strict-Transport-Security", "X-Content-Type-Options",
              "X-Frame-Options", "X-Request-ID"):
        assert r.headers.get(h), f"{h} missing on a 500"


if __name__ == "__main__":
    import traceback
    tests = [
        ("magic-bytes rejects junk before engine", test_magic_bytes_rejects_junk_before_engine),
        ("valid dxf passes magic-bytes", test_valid_dxf_passes_magic_bytes),
        ("CSP + HSTS present", test_csp_and_hsts_present),
        ("request-id sanitized", test_request_id_sanitized),
        ("valid request-id passes through", test_valid_request_id_passes_through),
        ("engine error hides internals", test_engine_error_hides_internals),
        ("unhandled 500 carries security headers", test_unhandled_500_carries_security_headers),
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
    print(f"\nhardening tests: {passed}/{passed+failed} passed.")
    sys.exit(0 if failed == 0 else 1)
