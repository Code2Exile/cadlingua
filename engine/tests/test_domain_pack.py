#!/usr/bin/env python3
"""A broken domain pack stops the run with its path and the cause; it no longer turns into {} silently.

Run:  python engine/tests/test_domain_pack.py
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPO = ROOT.parent
sys.path.insert(0, str(ROOT))

from cadlingua.domain_pack import DomainPackError, check_domain_pack  # noqa: E402


def _write(tmp: Path, text: str, name: str = "pack.json") -> Path:
    p = tmp / name
    p.write_text(text, encoding="utf-8")
    return p


def test_valid_and_absent_packs():
    assert check_domain_pack(None) == {} and check_domain_pack("  ") == {}
    pack = check_domain_pack(ROOT / "domains" / "example_industrial.json")
    assert "preserve_patterns" in pack
    title_block = check_domain_pack(REPO / "public_corpus" / "domains" / "titleblock_es_de.json")
    assert title_block["short_direct_translations"] == {"DE|DE": "VON"}
    print("  [PASS] no pack = {}; the example pack loads")


def test_broken_packs_name_path_and_cause():
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        cases = {
            "not valid JSON": _write(tmp, '{"preserve_patterns": ["a",]}', "case0.json"),
            "must be a JSON object": _write(tmp, "[1, 2]", "case1.json"),
            '"preserve_patterns" must be a list': _write(tmp, '{"preserve_patterns": "x"}', "case2.json"),
            "invalid regular expression": _write(tmp, '{"preserve_patterns": ["(unclosed"]}', "case3.json"),
            "[from, to] pairs": _write(tmp, '{"overflow_abbreviations": ["x"]}', "case4.json"),
            '"short_translatable_words" must be a list': _write(tmp, '{"short_translatable_words": "PESO"}', "case5.json"),
            "non-empty strings": _write(tmp, '{"short_translatable_words": [1, "PESO"]}', "case7.json"),
            '"WORD|LANG"': _write(tmp, '{"short_direct_translations": {"DE": "VON"}}', "case6.json"),
        }
        for cause, path in cases.items():
            try:
                check_domain_pack(path)
            except DomainPackError as exc:
                msg = str(exc)
                assert str(path) in msg and cause in msg, (cause, msg)
            else:
                raise AssertionError(f"accepted a broken pack: {cause}")
        try:
            check_domain_pack(tmp / "missing.json")
        except DomainPackError as exc:
            assert "not found" in str(exc) and "missing.json" in str(exc), str(exc)
        else:
            raise AssertionError("accepted a missing pack")
    print("  [PASS] missing, invalid JSON, wrong shape, bad regex, bad pairs: each names the path and the cause")


def test_cli_and_web_fail_at_startup():
    env = {k: v for k, v in os.environ.items() if k not in ("DEEPL_API_KEY", "ENGINE_MOCK", "DOMAIN_PACK")}
    env.update(PYTHONIOENCODING="utf-8", ENGINE_DEMO="1")
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        bad = _write(tmp, '{"preserve_patterns": ["a",]}')
        cfg = tmp / "cfg.json"
        cfg.write_text(json.dumps({"domain_pack": str(bad)}), encoding="utf-8")
        r = subprocess.run([sys.executable, "-m", "cadlingua.cli", str(REPO / "public_corpus" / "demo_piece_es.dxf"),
                            "--config", str(cfg), "-o", str(tmp / "o.dxf")],
                           cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
        assert r.returncode == 1, (r.returncode, r.stderr[-300:])
        errors = [l for l in r.stderr.splitlines() if l.startswith("ERROR")]
        assert len(errors) == 1 and str(bad) in errors[0] and "not valid JSON" in errors[0], r.stderr[-400:]
        assert not (tmp / "o.dxf").exists(), "a broken pack must not leave a translated file"
        r = subprocess.run([sys.executable, "-c", "import app.main"], cwd=REPO / "backend",
                           env=dict(env, DOMAIN_PACK=str(bad)), capture_output=True, text=True, timeout=120)
        assert r.returncode != 0, "the web app must refuse to start with a broken pack"
        assert str(bad) in r.stderr and "not valid JSON" in r.stderr, r.stderr[-400:]
    print("  [PASS] CLI (exit 1, one ERROR line) and web app (refuses to start) name the broken pack")


def test_engine_raises_on_broken_pack():
    """The engine itself (not only the CLI start-up check) stops with the pack path and the cause."""
    from cadlingua.demo import DemoTranslator
    from cadlingua.engines.dxf_translator import DWGDXFTranslator
    src = REPO / "public_corpus" / "demo_piece_es.dxf"
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        cases = {"not valid JSON": _write(tmp, '{"preserve_patterns": ["a",]}', "bad.json"),
                 "not found": tmp / "missing.json"}
        for cause, pack in cases.items():
            engine = DWGDXFTranslator({"deepl_api_key": "demo", "target_lang": "DE", "source_lang": "ES",
                                       "use_glossaries": False, "disable_langdetect": True,
                                       "domain_pack": str(pack)})
            engine.translator = DemoTranslator()
            out = tmp / f"out_{pack.stem}.dxf"
            try:
                engine.translate_document(src, out)
            except DomainPackError as exc:
                assert str(pack) in str(exc) and cause in str(exc), str(exc)
            else:
                raise AssertionError(f"translated with a broken pack ({cause})")
            assert not out.exists(), "a broken pack must not leave a translated file"
    print("  [PASS] the engine raises DomainPackError naming the file for an invalid and a missing pack")


def test_title_block_words_need_the_pack():
    """V16 end to end: the page indicator DE becomes VON only with the example pack; without it the
    core keeps the 2-letter label as it is and PESO is not sent to translation."""
    import ezdxf
    from cadlingua.demo import DemoTranslator
    from cadlingua.engines.dxf_translator import DWGDXFTranslator
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        src = tmp / "cajetin.dxf"
        doc = ezdxf.new("R2018", setup=True)
        for i, text in enumerate(["PESO", "1", "DE", "2"]):
            doc.modelspace().add_text(text).set_placement((10 * i, 0))
        doc.saveas(str(src))
        finals = {}
        for name, pack in (("core", None), ("pack", REPO / "public_corpus" / "domains" / "titleblock_es_de.json")):
            cfg = {"deepl_api_key": "demo", "target_lang": "DE", "source_lang": "ES", "use_glossaries": False,
                   "disable_langdetect": True}
            if pack:
                cfg["domain_pack"] = str(pack)
            engine = DWGDXFTranslator(cfg)
            engine.translator = DemoTranslator()
            engine.translate_document(src, tmp / f"{name}.dxf")
            finals[name] = {l["original"]: (l["final"], l["state"]) for l in engine.manifest["labels"]}
        assert finals["core"]["DE"][0] == "DE" and finals["core"]["PESO"][0] == "PESO", finals["core"]
        assert finals["pack"]["DE"] == ("VON", "translated"), finals["pack"]
        assert finals["pack"]["PESO"][1] == "translated", finals["pack"]
    print("  [PASS] without the pack DE and PESO stay as they are; with it DE -> VON and PESO is translated")


if __name__ == "__main__":
    import traceback
    tests = [test_valid_and_absent_packs, test_broken_packs_name_path_and_cause, test_cli_and_web_fail_at_startup,
             test_engine_raises_on_broken_pack, test_title_block_words_need_the_pack]
    failed = 0
    for fn in tests:
        try:
            fn()
        except Exception as e:
            failed += 1
            print(f"  [FAIL] {fn.__name__}: {e}")
            traceback.print_exc(limit=3)
    print(f"\ndomain-pack: {len(tests) - failed}/{len(tests)} passed.")
    sys.exit(1 if failed else 0)
