"""Demo engine end to end: real DXF engine + fake translator, through the HTTP API.

Guards two regressions found by a fresh-install test:
  1. ENGINE_DEMO must return a VALID DXF (labels marked "[DE] ..."), not a corrupted file.
  2. The trust headers must carry the input's silent gaps: a drawing with text inside
     anonymous blocks must NOT come back as "no risk".
Runs directly (python backend/tests/test_demo_engine.py) or via run_tests.py.
"""
from __future__ import annotations

import importlib
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPO = ROOT.parent
sys.path.insert(0, str(ROOT))


def _client():
    os.environ.update(ENGINE_MOCK="0", ENGINE_DEMO="1", AUTH_DEV="1", DEV_TIER="paid")
    os.environ.pop("DEEPL_API_KEY", None)
    import app.main as m
    importlib.reload(m)
    from fastapi.testclient import TestClient
    return TestClient(m.app)


def _post(client, path: Path):
    with path.open("rb") as fh:
        return client.post("/api/translate", files={"file": (path.name, fh, "application/dxf")},
                           data={"target_lang": "DE"})


def test_demo_returns_valid_marked_dxf():
    import ezdxf
    r = _post(_client(), REPO / "public_corpus" / "demo_piece_es.dxf")
    assert r.status_code == 200, r.text
    assert r.headers["X-Mock-Translation"] == "true"
    assert int(r.headers["X-Translated-Count"]) > 0
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "out.dxf"
        out.write_bytes(r.content)               # readfile detects the DXF encoding
        doc = ezdxf.readfile(str(out))
        texts = [e.dxf.text for e in doc.modelspace().query("TEXT")]
    assert any(t.startswith("[DE] ") for t in texts), texts
    assert "R5" in texts, texts          # dimensions stay verbatim
    print(f"  [PASS] demo DXF valid, {len(texts)} TEXT entities, labels marked")


def test_anonymous_block_text_is_reported():
    r = _post(_client(), REPO / "public_corpus" / "ezdxf_mit" / "acad_table_simple.dxf")
    assert r.status_code == 200, r.text
    anon = int(r.headers["X-Anon-Block-Count"])
    assert anon > 0, f"expected text in anonymous blocks to be counted, got {anon}"
    assert r.headers["X-Any-Silent-Risk"] == "true", r.headers["X-Any-Silent-Risk"]
    print(f"  [PASS] anonymous-block text reported: {anon}, silent risk flagged")


if __name__ == "__main__":
    import traceback
    tests = [test_demo_returns_valid_marked_dxf, test_anonymous_block_text_is_reported]
    failed = 0
    for fn in tests:
        try:
            fn()
        except Exception as e:
            failed += 1
            print(f"  [FAIL] {fn.__name__}: {e}")
            traceback.print_exc(limit=3)
    print(f"\ndemo-engine: {len(tests) - failed}/{len(tests)} passed.")
    sys.exit(1 if failed else 0)
