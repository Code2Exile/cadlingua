"""Demo engine end to end: real DXF engine + fake translator, through the HTTP API.

Guards two regressions found by a fresh-install test:
  1. ENGINE_DEMO must return a VALID DXF (labels marked "[DE] ..."), not a corrupted file.
  2. The trust headers must carry the input's silent gaps: a drawing with text inside
     anonymous blocks must NOT come back as "no risk".
And the per-label report: label counts by state in the headers, the manifest in a ZIP on
request, and a clear 422 (no file) when the checks before delivery reject the drawing.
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


def test_headers_count_labels_by_state():
    r = _post(_client(), REPO / "public_corpus" / "demo_piece_es.dxf")
    assert r.status_code == 200, r.text
    h = r.headers
    got = {k: h[f"X-Labels-{k}"] for k in ("Total", "Translated", "Preserved", "Failed",
                                           "Unsupported", "Needs-Review")}
    assert got == {"Total": "6", "Translated": "1", "Preserved": "4", "Failed": "0",
                   "Unsupported": "0", "Needs-Review": "1"}, got
    # one stacked tolerance was flattened: a label to review, so not "complete"
    assert h["X-Coverage"] == "needs_review" and h["X-Validation"] == "passed", (h["X-Coverage"], h["X-Validation"])
    assert h["X-Any-Silent-Risk"] == "true"
    r = _post(_client(), REPO / "public_corpus" / "ezdxf_mit" / "acad_table_simple.dxf")
    assert (r.headers["X-Labels-Unsupported"], r.headers["X-Labels-Preserved"],
            r.headers["X-Coverage"]) == ("1", "6", "incomplete"), dict(r.headers)
    print("  [PASS] X-Labels-* by state; demo_piece_es -> needs_review, AutoCAD table -> incomplete (1 text cell)")


def test_manifest_zip_holds_the_drawing_and_its_manifest():
    import io
    import json
    import zipfile
    path = REPO / "public_corpus" / "demo_piece_es.dxf"
    with path.open("rb") as fh:
        r = _client().post("/api/translate?manifest=zip", files={"file": (path.name, fh, "application/dxf")},
                           data={"target_lang": "DE"})
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "application/zip", r.headers["content-type"]
    archive = zipfile.ZipFile(io.BytesIO(r.content))
    assert sorted(archive.namelist()) == ["demo_piece_es_DE.dxf", "demo_piece_es_DE.dxf.manifest.json"]
    manifest = json.loads(archive.read("demo_piece_es_DE.dxf.manifest.json").decode("utf-8"))
    assert manifest["schema"] == "cadlingua.manifest/1" and manifest["demo"] is True
    assert str(manifest["counts"]["total"]) == r.headers["X-Labels-Total"] == str(len(manifest["labels"]))
    assert manifest["validation"]["status"] == "passed" and manifest["delivery"] == "delivered"
    assert all(l["handle"] and l["state"] and l["container"] for l in manifest["labels"])
    assert b"[DE] CHAPA DE ACERO" in archive.read("demo_piece_es_DE.dxf")
    print(f"  [PASS] ?manifest=zip: drawing + manifest with {len(manifest['labels'])} label records")


def test_rejected_delivery_is_a_clear_422_without_a_file():
    client = _client()
    import app.main as m

    class BadSave(m.engine._cls):
        def _save_document(self, doc, path):
            doc.modelspace().query("TEXT").first.dxf.text = "ANOTHER TEXT"
            super()._save_document(doc, path)

    m.engine._cls = BadSave
    r = _post(client, REPO / "public_corpus" / "demo_piece_es.dxf")
    assert r.status_code == 422, (r.status_code, r.text[:300])
    error = r.json()["error"]
    assert "rejected by the post-translation checks" in error and "saved_file_matches" in error, error
    assert "not delivered" in error and "X-Translated-Count" not in r.headers, error
    assert b"SECTION" not in r.content, "a rejected drawing was sent anyway"
    print(f"  [PASS] rejected delivery -> 422, no drawing in the body: {error[:90]}...")


if __name__ == "__main__":
    import traceback
    tests = [test_demo_returns_valid_marked_dxf, test_anonymous_block_text_is_reported,
             test_headers_count_labels_by_state, test_manifest_zip_holds_the_drawing_and_its_manifest,
             test_rejected_delivery_is_a_clear_422_without_a_file]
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
