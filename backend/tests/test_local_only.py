"""The web app answers only this machine, validates the target language and leaks no server path.

No login exists, so the guards are: Origin and Host of a write request must be this machine (or listed),
`target_lang` has the shape of a DeepL code, the manifest in the API response carries no path of the server,
and the temporary folder of a request is removed on every path.

Runs under pytest or directly. No network.
"""
from __future__ import annotations

import importlib
import io
import json
import os
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPO = ROOT.parent
sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient  # noqa: E402

DXF = (REPO / "public_corpus" / "demo_piece_es.dxf").read_bytes()
FILES = {"file": ("plano.dxf", DXF, "application/dxf")}


def _client(**env):
    for key in ("ALLOWED_HOSTS", "CORS_ORIGINS"):
        os.environ.pop(key, None)
    os.environ.update(ENGINE_DEMO="1")
    os.environ.pop("ENGINE_MOCK", None)
    for k, v in env.items():
        os.environ[k] = str(v)
    import app.main as m
    importlib.reload(m)
    return m, TestClient(m.app, base_url="http://127.0.0.1", raise_server_exceptions=False)


def _leftovers() -> set[str]:
    return {p.name for p in Path(tempfile.gettempdir()).glob("cadlingua_*")}


def test_target_lang_has_the_shape_of_a_language_code():
    m, c = _client()
    before = _leftovers()
    for bad in ("DE\nX-Injected: 1", "../../../x", "DEUTSCH", "D", "DE-", "1E", "EN_GB", "DE;rm"):
        r = c.post("/api/translate", files=FILES, data={"target_lang": bad})
        assert r.status_code == 400 and "language code" in r.text, (bad, r.status_code, r.text[:120])
        assert "x-injected" not in r.headers
    assert _leftovers() == before, "a refused request left a temporary folder"
    r = c.post("/api/translate", files=FILES, data={"target_lang": " de "})
    assert r.status_code == 200 and r.headers["x-target-lang"] == "DE", r.headers
    r = c.post("/api/translate", files=FILES, data={"target_lang": "en-gb"})
    assert r.headers["x-target-lang"] == "EN-GB"
    for bare, hint in (("EN", "EN-GB or EN-US"), ("pt", "PT-PT or PT-BR")):
        r = c.post("/api/translate", files=FILES, data={"target_lang": bare})
        assert r.status_code == 400 and f"use {hint}" in r.json()["error"], (bare, r.status_code, r.text[:120])
    for ok in ("EN-US", "PT-BR", "ZH-HANS"):
        assert c.post("/api/translate", files=FILES, data={"target_lang": ok}).status_code == 200, ok
    r = c.post("/api/translate", files=FILES)          # none: the configured default
    assert r.status_code == 200 and r.headers["x-target-lang"] == "DE"


def test_a_default_target_without_region_stops_the_start():
    import subprocess
    env = {k: v for k, v in os.environ.items() if k not in ("DEEPL_API_KEY", "TARGET_LANG")}
    env.update(ENGINE_DEMO="1", PYTHONIOENCODING="utf-8")
    for bad, hint in (("EN", "EN-GB or EN-US"), ("de;x", "language code")):
        r = subprocess.run([sys.executable, "-c", "import app.main"], cwd=ROOT, env=dict(env, TARGET_LANG=bad),
                           capture_output=True, text=True, timeout=120)
        assert r.returncode != 0 and "TARGET_LANG" in r.stderr and hint in r.stderr, (bad, r.stderr[-300:])


def test_a_page_from_another_origin_cannot_translate():
    m, c = _client()
    cross = {"Origin": "https://evil.example", "Sec-Fetch-Site": "cross-site"}
    r = c.post("/api/translate", files=FILES, headers=cross)
    assert r.status_code == 403 and "another web origin" in r.text and "x-labels-total" not in r.headers
    assert r.headers["x-content-type-options"] == "nosniff", "the refusal carries the security headers too"
    assert c.post("/api/translate", files=FILES, headers={"Origin": "null"}).status_code == 403
    assert c.post("/api/translate", files=FILES, headers={"Origin": "http://127.0.0.1.evil.example"}).status_code == 403
    # DNS rebinding: another name pointing at this machine sends its own name as Host
    assert c.post("/api/translate", files=FILES, headers={"Host": "evil.example"}).status_code == 403
    # this machine, with or without Origin (curl and scripts send none), is let through
    for headers in ({}, {"Origin": "http://localhost:8000"}, {"Origin": "http://127.0.0.1:8000"},
                    {"Origin": "http://[::1]:8000"}, {"Host": "localhost:8000"}):
        r = c.post("/api/translate", files=FILES, headers=headers)
        assert r.status_code == 200, (headers, r.status_code, r.text[:100])
    # reading stays open: only writes are guarded
    assert c.get("/api/health", headers={"Host": "evil.example"}).status_code == 200


def test_listed_hosts_and_cors_origins_are_allowed():
    m, c = _client(ALLOWED_HOSTS="drawings.example, 192.168.1.5")
    assert c.post("/api/translate", files=FILES, headers={"Host": "drawings.example:8000"}).status_code == 200
    assert c.post("/api/translate", files=FILES, headers={"Host": "192.168.1.5:8000",
                                                         "Origin": "http://192.168.1.5:8000"}).status_code == 200
    assert c.post("/api/translate", files=FILES, headers={"Host": "other.example"}).status_code == 403
    m, c = _client(CORS_ORIGINS="https://panel.example")
    assert c.post("/api/translate", files=FILES, headers={"Origin": "https://panel.example"}).status_code == 200
    assert c.post("/api/translate", files=FILES, headers={"Origin": "https://evil.example"}).status_code == 403


def test_manifest_in_the_response_has_no_server_path():
    m, c = _client()
    r = c.post("/api/translate?manifest=zip", files=FILES)
    assert r.status_code == 200
    archive = zipfile.ZipFile(io.BytesIO(r.content))
    assert archive.namelist() == ["plano_DE.dxf", "plano_DE.dxf.manifest.json"]
    text = archive.read("plano_DE.dxf.manifest.json").decode("utf-8")
    manifest = json.loads(text)
    assert manifest["input"]["path"] == "plano.dxf" and manifest["output"]["path"] == "plano_DE.dxf"
    assert manifest["input"]["sha256"] and manifest["output"]["sha256"]
    tmp = tempfile.gettempdir()
    for needle in ("cadlingua_", tmp, tmp.replace("\\", "/"), tmp.replace("\\", "\\\\"), "Users", "AppData"):
        assert needle not in text, f"the manifest still holds {needle!r}"


def test_temporary_folder_is_removed_when_the_upload_cannot_be_written():
    m, c = _client()
    before = _leftovers()

    async def disk_full(*args, **kwargs):
        raise OSError(28, "No space left on device")

    real = m._write_head_then_stream
    m._write_head_then_stream = disk_full
    try:
        r = c.post("/api/translate", files=FILES)
    finally:
        m._write_head_then_stream = real
    assert r.status_code == 500 and "space" not in r.text, r.text[:120]
    assert _leftovers() == before, "the temporary folder of a failed request was left behind"


def test_total_translator_failure_is_a_502_and_leaves_nothing():
    from cadlingua.demo import DemoTranslator

    class Outage(DemoTranslator):
        def translate_text(self, text, target_lang="DE", **kwargs):
            raise RuntimeError("simulated outage, internal detail 4711")

    m, c = _client()
    before = _leftovers()
    m.engine._demo_cls = Outage
    r = c.post("/api/translate", files=FILES, data={"target_lang": "DE"})
    assert r.status_code == 502, (r.status_code, r.text[:200])
    error = r.json()["error"]
    assert "translator failed for every label; nothing was written" in error, error
    assert "4711" not in r.text, "the cause stays in the log"
    assert _leftovers() == before
    # any other RuntimeError of the engine is still the generic 500
    def boom(self, *args, **kwargs):
        raise RuntimeError("something else")
    m.engine._demo_cls = DemoTranslator
    m.engine._cls = type("Boom", (m.engine._cls,), {"translate_document": boom})
    assert c.post("/api/translate", files=FILES).status_code == 500
    assert _leftovers() == before


def test_an_engine_that_writes_nothing_is_logged_with_the_request_id():
    """The engine returns without an error and without the drawing: the 500 names the request id
    and the server log says what the folder held, so the case can be traced."""
    import logging

    records: list[logging.LogRecord] = []

    class Keep(logging.Handler):
        def emit(self, record):
            records.append(record)

    def writes_nothing(self, in_path, out_path):
        return out_path                      # no error, no file

    m, c = _client()
    before = _leftovers()
    m.engine._cls = type("Silent", (m.engine._cls,), {"translate_document": writes_nothing})
    handler = Keep(level=logging.ERROR)
    logging.getLogger("cadlingua").addHandler(handler)
    try:
        r = c.post("/api/translate", files=FILES, data={"target_lang": "DE"})
    finally:
        logging.getLogger("cadlingua").removeHandler(handler)
    rid = r.headers["x-request-id"]
    assert r.status_code == 500, (r.status_code, r.text[:200])
    assert f"See the server log for request {rid}" in r.json()["error"], r.text[:200]
    assert "cadlingua_" not in r.text and "Temp" not in r.text, "no server path in the answer"
    logged = [x for x in records if x.getMessage() == "translate.no_output_file"]
    assert logged and logged[0].request_id == rid, [x.getMessage() for x in records]
    assert "input.dxf" in logged[0].folder_contents, logged[0].folder_contents
    assert _leftovers() == before, "the temporary folder was left behind"


def test_validation_passed_unverified_reaches_the_headers():
    from app.engine_iface import report_headers
    manifest = {"counts": {"translated": 2, "preserved": 0, "needs_review": 0, "unsupported": 0, "failed": 0, "total": 2},
                "coverage": "complete", "validation": {"status": "passed_unverified", "unverified_entities": 3}}
    headers = report_headers({"manifest": manifest})
    assert headers["X-Validation"] == "passed_unverified" and headers["X-Unverified-Entities"] == "3", headers
    assert headers["X-Any-Silent-Risk"] == "true", "unverified geometry must not read as no risk"
    manifest["validation"] = {"status": "passed", "unverified_entities": 0}
    headers = report_headers({"manifest": manifest})
    assert headers["X-Validation"] == "passed" and "X-Unverified-Entities" not in headers
    js = (ROOT / "app" / "static" / "app.js").read_text(encoding="utf-8")
    assert "X-Unverified-Entities" in js and 'h === "X-Validation" && v !== "passed"' in js, "the page must show it"


def test_the_target_language_rule_is_the_engines_not_a_copy():
    import cadlingua.runtime as runtime
    from app import security
    source = (ROOT / "app" / "security.py").read_text(encoding="utf-8")
    assert "REGION_REQUIRED" not in source and "A-Z]{2}" not in source, "security.py keeps its own copy of the rule"
    assert security.target_lang_error("EN") == runtime.target_lang_error("EN")
    m, c = _client()
    runtime.REGION_REQUIRED["ZH"] = "ZH-HANS or ZH-HANT"
    try:
        r = c.post("/api/translate", files=FILES, data={"target_lang": "zh"})
        assert r.status_code == 400 and "use ZH-HANS or ZH-HANT" in r.json()["error"], r.text[:150]
    finally:
        del runtime.REGION_REQUIRED["ZH"]


def test_the_default_target_is_normalised_and_a_numeric_region_is_accepted():
    """TARGET_LANG=" de " passed the start-up check and was then used as typed, spaces included;
    and es-419, a target DeepL has, was a 400."""
    try:
        m, c = _client(TARGET_LANG=" de ")
        assert m.settings.target_lang == "DE", repr(m.settings.target_lang)
        r = c.post("/api/translate", files=FILES)                      # no target_lang: the default
        assert r.status_code == 200 and r.headers["X-Target-Lang"] == "DE", (r.status_code, dict(r.headers))
        assert 'filename="plano_DE.dxf"' in r.headers["content-disposition"], r.headers["content-disposition"]
        r = c.post("/api/translate", files=FILES, data={"target_lang": " es-419 "})
        assert r.status_code == 200 and r.headers["X-Target-Lang"] == "ES-419", (r.status_code, r.text[:150])
        r = c.post("/api/translate", files=FILES, data={"target_lang": "es-41"})
        assert r.status_code == 400, r.status_code
    finally:
        os.environ.pop("TARGET_LANG", None)


def test_docs_never_publish_the_port_on_every_interface():
    """The service has no login: every `-p` of a docker command in the docs binds 127.0.0.1."""
    for name in ("DEPLOY.md", "README.md", "SECURITY.md"):
        text = (REPO / name).read_text(encoding="utf-8")
        tokens = text.split()
        for i, token in enumerate(tokens[:-1]):
            if token == "-p":
                assert tokens[i + 1].startswith("127.0.0.1:"), (name, tokens[i + 1])
    assert "ALLOWED_HOSTS" in (REPO / "DEPLOY.md").read_text(encoding="utf-8")


if __name__ == "__main__":
    import traceback
    tests = [test_target_lang_has_the_shape_of_a_language_code, test_a_default_target_without_region_stops_the_start,
             test_a_page_from_another_origin_cannot_translate,
             test_listed_hosts_and_cors_origins_are_allowed, test_manifest_in_the_response_has_no_server_path,
             test_temporary_folder_is_removed_when_the_upload_cannot_be_written,
             test_total_translator_failure_is_a_502_and_leaves_nothing,
             test_an_engine_that_writes_nothing_is_logged_with_the_request_id,
             test_validation_passed_unverified_reaches_the_headers,
             test_the_target_language_rule_is_the_engines_not_a_copy,
             test_the_default_target_is_normalised_and_a_numeric_region_is_accepted,
             test_docs_never_publish_the_port_on_every_interface]
    failed = 0
    for fn in tests:
        try:
            fn()
            print(f"  [PASS] {fn.__name__}")
        except Exception as e:
            failed += 1
            print(f"  [FAIL] {fn.__name__}: {e}")
            traceback.print_exc(limit=3)
    print(f"\nlocal-only: {len(tests) - failed}/{len(tests)} passed.")
    sys.exit(1 if failed else 0)
