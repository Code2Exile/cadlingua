#!/usr/bin/env python3
"""The downloaded AutoCAD examples in public_corpus/web/ keep the counts the README states.

Runs the real engine with the demo translator (no key, no network). Also checks provenance:
SOURCES.md must name every file and the upstream commit, and each .dwg must be a DWG.

Run:  python engine/tests/test_web_corpus.py
"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT.parent / "public_corpus" / "web"
SOURCES = (ROOT.parent / "public_corpus" / "SOURCES.md").read_text(encoding="utf-8")
sys.path.insert(0, str(ROOT))

from cadlingua import telemetry  # noqa: E402
from cadlingua.demo import DemoTranslator  # noqa: E402
from cadlingua.engines.dxf_translator import DWGDXFTranslator  # noqa: E402

# name -> (translated, skipped, anonymous_block_text_count), as printed in the README Examples table
EXPECTED = {
    "table-2018": (0, 0, 7),
    "omd-plan-2018": (0, 0, 8),
    "attrib-2018": (1, 3, 0),
    "leader-2018": (1, 0, 0),
}
# Apache-2.0 example: DXF only (no .dwg), same demo-mode counts as the README row and the attribution files.
APACHE = {"EXA-CIV-SEC-001": (28, 54, 0)}


def test_counts_match_the_readme():
    for name, (translated, skipped, anon) in {**EXPECTED, **APACHE}.items():
        engine = DWGDXFTranslator({"deepl_api_key": "demo", "target_lang": "DE", "source_lang": "EN",
                                   "use_glossaries": False, "disable_langdetect": True})
        engine.translator = DemoTranslator()
        with tempfile.TemporaryDirectory() as tmp:
            engine.translate_document(WEB / f"{name}.dxf", Path(tmp) / "o.dxf")
        got = (engine.translated_count, engine.skipped_count,
               telemetry.scan_doc(WEB / f"{name}.dxf")["anonymous_block_text_count"])
        assert got == (translated, skipped, anon), (name, got)
        assert engine.failed_count == 0, name
    readme = (ROOT.parent / "README.md").read_text(encoding="utf-8")
    for name in {**EXPECTED, **APACHE}:
        assert f"{name}.dxf" in readme, name
    print("  [PASS] five examples: translated / skipped / anonymous-block counts equal the README table")


def test_provenance_recorded():
    assert "24bade9e502265329709977d8f5b6d2cdcfc76d2" in SOURCES, "upstream commit missing"
    assert "CC0" in SOURCES
    for name in EXPECTED:
        assert f"{name}.dwg" in SOURCES and (WEB / f"{name}.dwg").is_file(), name
        magic = (WEB / f"{name}.dwg").read_bytes()[:6]
        assert magic == b"AC1032", (name, magic)          # AutoCAD 2018 DWG
    commit = "c225b86f53bb197c9fd48be52356c5ec878f7d87"
    notice = (WEB / "EXA-CIV-SEC-001.NOTICE.txt").read_text(encoding="utf-8")
    third_party = (ROOT.parent / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")
    for text in (SOURCES, notice, third_party):
        assert commit in text and "Apache" in text, "Apache example: commit or licence missing"
    assert "Copyright 2026 African River Corridors Limited" in notice
    assert "Copyright 2026 African River Corridors Limited" in third_party, "attribution missing"
    assert (WEB / "EXA-CIV-SEC-001.dxf").stat().st_size == 133797, "the Apache example must stay unmodified"
    print("  [PASS] SOURCES.md names the commit, the licence and every file; the .dwg files are AC1032")


if __name__ == "__main__":
    import traceback
    tests = [test_counts_match_the_readme, test_provenance_recorded]
    failed = 0
    for fn in tests:
        try:
            fn()
        except Exception as e:
            failed += 1
            print(f"  [FAIL] {fn.__name__}: {e}")
            traceback.print_exc(limit=3)
    print(f"\nweb-corpus: {len(tests) - failed}/{len(tests)} passed.")
    sys.exit(1 if failed else 0)
