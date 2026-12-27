"""An upload over MAX_UPLOAD_MB answers 413, leaves no folder behind and never reaches the engine."""
from __future__ import annotations

import importlib
import sys
import tempfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

START = b"0\r\nSECTION\r\n2\r\nHEADER\r\n0\r\nENDSEC\r\n"
MB = 1024 * 1024


@pytest.mark.parametrize("limit_mb, size, expected", [
    (2, 2 * MB, 200),          # exactly the limit
    (2, 2 * MB + 1, 413),      # found while the rest is read
    (0, 100, 413),             # found in the first chunk
])
def test_upload_limit(monkeypatch, tmp_path, limit_mb, size, expected):
    monkeypatch.setenv("MAX_UPLOAD_MB", str(limit_mb))
    import app.main as m
    importlib.reload(m)
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    from fastapi.testclient import TestClient
    client = TestClient(m.app, base_url="http://127.0.0.1")
    r = client.post("/api/translate", files={"file": ("big.dxf", START.ljust(size, b"\n"), "application/dxf")})
    assert r.status_code == expected, r.text[:200]
    assert len(m.engine.calls) == (1 if expected == 200 else 0)
    assert not list(tmp_path.glob("cadlingua_*")), "temporary folder left behind"


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))
