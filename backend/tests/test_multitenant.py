"""Multi-tenant glossary routing : per-call, no singleton bleed.

Engine-level: LocalMockEngine echoes the glossary_id it was called with.
Route-level: /api/translate passes user.glossary_id through (X-Glossary-Id).

Runs via pytest OR directly:  python tests/test_multitenant.py
"""
from __future__ import annotations

import importlib
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.engine_iface import LocalMockEngine, TranslatorEngine  # noqa: E402

# Valid minimal DXF (>=64 bytes, magic-bytes-clean)
DXF = ("t.dxf",
       b"0\r\nSECTION\r\n2\r\nHEADER\r\n0\r\nENDSEC\r\n0\r\nSECTION\r\n2\r\n"
       b"ENTITIES\r\n0\r\nENDSEC\r\n0\r\nEOF\r\n",
       "application/dxf")


def test_mock_satisfies_protocol():
    assert isinstance(LocalMockEngine(), TranslatorEngine)


def test_no_bleed_between_glossaries():
    e = LocalMockEngine()
    d = Path(tempfile.mkdtemp(prefix="mt_"))
    (d / "in.dxf").write_text("DRAWING")
    o1, o2 = d / "o1.dxf", d / "o2.dxf"
    e.translate_document(d / "in.dxf", o1, target_lang="DE", glossary_id="g-A")
    e.translate_document(d / "in.dxf", o2, target_lang="EN", glossary_id="g-B")
    assert "glossary=g-A" in o1.read_text()
    assert "glossary=g-B" in o2.read_text()
    # each call recorded its own routing — no shared/mutated state
    assert e.calls == [
        {"target_lang": "DE", "glossary_id": "g-A"},
        {"target_lang": "EN", "glossary_id": "g-B"},
    ]


def test_no_glossary_fallback():
    e = LocalMockEngine()
    d = Path(tempfile.mkdtemp(prefix="mt_"))
    (d / "in.dxf").write_text("DRAWING")
    o = d / "o.dxf"
    e.translate_document(d / "in.dxf", o, target_lang="DE", glossary_id=None)
    assert "glossary=None" in o.read_text()


def test_route_passes_glossary_id_per_user():
    """A paid dev user carries glossary_id='dev-glossary'; the route surfaces it,
    proving the per-call routing reaches the engine (not a global singleton)."""
    os.environ.update(ENGINE_MOCK="1", DEV_TIER="paid")
    import app.main as m
    importlib.reload(m)
    from fastapi.testclient import TestClient
    c = TestClient(m.app)
    r = c.post("/api/translate", files={"file": DXF})
    assert r.status_code == 200, r.text
    assert r.headers.get("X-Glossary-Id") == "dev-glossary"


if __name__ == "__main__":
    import traceback
    tests = [
        ("mock satisfies Protocol", test_mock_satisfies_protocol),
        ("no bleed between glossaries", test_no_bleed_between_glossaries),
        ("no-glossary fallback", test_no_glossary_fallback),
        ("route passes glossary_id", test_route_passes_glossary_id_per_user),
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
    print(f"\nmulti-tenant tests: {passed}/{passed+failed} passed.")
    sys.exit(0 if failed == 0 else 1)
