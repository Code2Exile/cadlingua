"""`require_complete` on /api/translate: the web counterpart of `cadlingua --require-complete`.

A drawing that is delivered but not settled answers 409 instead of 200, so a script does not take it
for a finished translation. The drawing (and its manifest, with ?manifest=zip) is still the body.
Without the field nothing changes. Runs under pytest or directly.
"""
from __future__ import annotations

import importlib
import io
import json
import os
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPO = ROOT.parent
sys.path.insert(0, str(ROOT))

PIECE = REPO / "public_corpus" / "demo_piece_es.dxf"               # one label to review
LEADER = REPO / "public_corpus" / "web" / "leader-2018.dxf"        # every label translated


def _client(mock: bool = False):
    os.environ.update(ENGINE_MOCK="1" if mock else "0", ENGINE_DEMO="0" if mock else "1")
    os.environ.pop("DEEPL_API_KEY", None)
    import app.main as m
    importlib.reload(m)
    from fastapi.testclient import TestClient
    return TestClient(m.app, base_url="http://127.0.0.1")


def _post(client, path: Path, url: str = "/api/translate", **data):
    with path.open("rb") as fh:
        return client.post(url, files={"file": (path.name, fh, "application/dxf")},
                           data={"target_lang": "DE", **data})


def test_a_drawing_that_is_not_settled_answers_409_with_the_drawing():
    r = _post(_client(), PIECE, require_complete="true")
    assert r.status_code == 409, (r.status_code, r.text[:200])
    assert r.headers["X-Require-Complete"] == "not_met"
    assert r.headers["X-Coverage"] == "needs_review"
    assert 'filename="demo_piece_es_DE.dxf"' in r.headers["content-disposition"]
    assert b"[DE] CHAPA DE ACERO" in r.content, "the drawing must still be delivered"


def test_the_409_carries_the_manifest_when_asked():
    r = _post(_client(), PIECE, "/api/translate?manifest=zip", require_complete="true")
    assert r.status_code == 409 and r.headers["content-type"] == "application/zip"
    with zipfile.ZipFile(io.BytesIO(r.content)) as archive:
        assert sorted(archive.namelist()) == ["demo_piece_es_DE.dxf", "demo_piece_es_DE.dxf.manifest.json"]
        manifest = json.loads(archive.read("demo_piece_es_DE.dxf.manifest.json"))
    assert manifest["coverage"] == "needs_review"


def test_a_settled_drawing_answers_200():
    r = _post(_client(), LEADER, require_complete="true")
    assert r.status_code == 200, (r.status_code, r.text[:200])
    assert r.headers["X-Require-Complete"] == "met" and r.headers["X-Coverage"] == "complete"


def test_without_the_field_nothing_changes():
    client = _client()
    for data in ({}, {"require_complete": "false"}):
        r = _post(client, PIECE, **data)
        assert r.status_code == 200 and "X-Require-Complete" not in r.headers, (data, r.status_code)


def test_an_engine_without_a_manifest_is_never_complete():
    r = _post(_client(mock=True), PIECE, require_complete="true")
    assert r.status_code == 409 and r.headers["X-Coverage"] == "unknown", (r.status_code, dict(r.headers))


def test_the_rule_is_the_one_of_the_command_line():
    from cadlingua.manifest import is_settled
    assert is_settled("complete", "passed") and is_settled("no_labels", "passed")
    for coverage in ("needs_review", "incomplete", "unknown", None):
        assert not is_settled(coverage, "passed"), coverage
    for validation in ("passed_unverified", "failed", "not_run", None):
        assert not is_settled("complete", validation), validation


if __name__ == "__main__":
    import traceback
    tests = [fn for name, fn in list(globals().items()) if name.startswith("test_")]
    failed = 0
    for fn in tests:
        try:
            fn()
            print(f"  [PASS] {fn.__name__}")
        except Exception as e:
            failed += 1
            print(f"  [FAIL] {fn.__name__}: {e}")
            traceback.print_exc(limit=3)
    print(f"\nrequire-complete-api: {len(tests) - failed}/{len(tests)} passed.")
    sys.exit(1 if failed else 0)
