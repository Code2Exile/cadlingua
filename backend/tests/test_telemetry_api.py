"""Report surface on /api/translate. Runs via pytest OR directly.

Proves the trust counters reach the HTTP response. The mock engine has no per-label inventory,
so its coverage is `unknown`, never "complete"; the real engine adds X-Labels-* from the manifest
(see test_demo_engine.py). There is no completeness ratio, and a test fails if one comes back.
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


def _client():
    os.environ.update(ENGINE_MOCK="1", DEV_TIER="paid")  # paid bypasses quota
    import app.main as m
    importlib.reload(m)
    from fastapi.testclient import TestClient
    return TestClient(m.app)


def test_translate_surfaces_telemetry_headers():
    r = _client().post("/api/translate", files={"file": DXF})
    assert r.status_code == 200, r.text
    h = r.headers
    # all report headers present
    for k in ("X-Translated-Count", "X-Skipped-Count", "X-Failed-Count",
              "X-Proxy-Entity-Count", "X-Anon-Block-Count", "X-Gdt-Lossy-Count",
              "X-Coverage", "X-Validation", "X-Any-Silent-Risk"):
        assert k in h, f"missing header {k}"
    # mock values: 1 translated, 0 failed, no inventory -> coverage unknown, never "complete"
    assert h["X-Failed-Count"] == "0", h["X-Failed-Count"]
    assert h["X-Coverage"] == "unknown", h["X-Coverage"]
    assert h["X-Validation"] == "not_run", h["X-Validation"]
    assert "X-Labels-Total" not in h, "the mock engine has no label inventory to count"
    assert h["X-Any-Silent-Risk"] == "false", h["X-Any-Silent-Risk"]
    assert h["X-Mock-Translation"] == "true"
    print(f"  [PASS] report headers surfaced: coverage={h['X-Coverage']} "
          f"failed={h['X-Failed-Count']} silent_risk={h['X-Any-Silent-Risk']}")


def test_no_completeness_ratio_comes_back():
    """The ratio read 1.0 for a drawing with nothing translated. It must not return as a header,
    as the engine function, or as a local fallback formula in the web app."""
    r = _client().post("/api/translate", files={"file": DXF})
    assert not [k for k in r.headers if "completeness" in k.lower()], dict(r.headers)
    import app.main as m
    assert not hasattr(m, "_completeness"), "fallback completeness formula is back in app.main"
    for rel in ("backend/app/main.py", "backend/app/engine_iface.py", "backend/app/static/app.js",
                "engine/cadlingua/telemetry.py", "engine/cadlingua/runtime.py", "engine/cadlingua/cli.py"):
        text = (ROOT.parent / rel).read_text(encoding="utf-8").lower()
        if rel.endswith("telemetry.py"):
            assert "def completeness" not in text, rel
        else:
            assert "completeness" not in text, f"'completeness' is back in {rel}"
    print("  [PASS] no completeness ratio: not a header, not in app.main, not in the engine")


if __name__ == "__main__":
    import traceback
    tests = [test_translate_surfaces_telemetry_headers, test_no_completeness_ratio_comes_back]
    failed = 0
    for fn in tests:
        try:
            fn()
        except Exception as e:
            failed += 1
            print(f"  [FAIL] {fn.__name__}: {e}")
            traceback.print_exc(limit=3)
    print(f"\ntelemetry-api: {len(tests) - failed}/{len(tests)} passed.")
    sys.exit(1 if failed else 0)
