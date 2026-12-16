"""Telemetry surface on /api/translate. Runs via pytest OR directly.

Proves the trust counters reach the HTTP response. With the mock engine the doc-scan fields
(proxy/anon/gdt) are 0 and completeness is 1.0; when the real engine returns them the
SAME headers carry the full picture.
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
    # all telemetry headers present
    for k in ("X-Translated-Count", "X-Skipped-Count", "X-Failed-Count",
              "X-Proxy-Entity-Count", "X-Anon-Block-Count", "X-Gdt-Lossy-Count",
              "X-Completeness", "X-Any-Silent-Risk"):
        assert k in h, f"missing header {k}"
    # mock values: 1 translated, 0 failed -> completeness 1.0, no silent risk
    assert h["X-Failed-Count"] == "0", h["X-Failed-Count"]
    assert h["X-Completeness"] == "1.0", h["X-Completeness"]
    assert h["X-Any-Silent-Risk"] == "false", h["X-Any-Silent-Risk"]
    assert h["X-Mock-Translation"] == "true"
    print(f"  [PASS] telemetry headers surfaced: completeness={h['X-Completeness']} "
          f"failed={h['X-Failed-Count']} silent_risk={h['X-Any-Silent-Risk']}")


if __name__ == "__main__":
    import traceback
    try:
        test_translate_surfaces_telemetry_headers()
        print("\ntelemetry-api: 1/1 passed.")
        sys.exit(0)
    except Exception as e:
        print(f"  [FAIL] {e}")
        traceback.print_exc(limit=3)
        sys.exit(1)
