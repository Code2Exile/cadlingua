"""Exc-handler preserves custom headers.

The original handler built its own JSONResponse and dropped exc.headers —
so a 429's Retry-After never reached the client. This test fails if that patch
is reverted.

Runs via pytest OR directly:  python tests/test_errors.py
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from fastapi import FastAPI, HTTPException        # noqa: E402
from fastapi.testclient import TestClient          # noqa: E402

from app.main import http_handler                  # noqa: E402

probe = FastAPI()
probe.add_exception_handler(HTTPException, http_handler)


@probe.get("/boom")
async def boom():
    raise HTTPException(429, "Daily free limit reached.",
                        headers={"Retry-After": "60", "X-RateLimit-Remaining": "0"})


client = TestClient(probe)


def test_error_shape_and_headers_survive():
    r = client.get("/boom")
    assert r.status_code == 429
    body = r.json()
    assert body["error"] == "Daily free limit reached."
    assert "request_id" in body
    # The patch: exc.headers merged onto the response.
    assert r.headers.get("Retry-After") == "60", "Retry-After dropped — exc-handler patch reverted?"
    assert r.headers.get("X-RateLimit-Remaining") == "0"


if __name__ == "__main__":
    import traceback
    try:
        test_error_shape_and_headers_survive()
        print("  [PASS] exc-handler preserves custom headers")
        print("\nerror tests: 1/1 passed.")
        sys.exit(0)
    except Exception as e:
        print(f"  [FAIL] {e}")
        traceback.print_exc(limit=2)
        sys.exit(1)
