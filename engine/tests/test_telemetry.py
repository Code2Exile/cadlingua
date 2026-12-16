#!/usr/bin/env python3
"""Trust-telemetry tests.

Proves the counters AFLORAN (surface) the silent failure modes:
  - anonymous-block text: the engine SKIPS it silently; telemetry COUNTS it.
  - GD&T \\S stack fractions: counted (lossy-by-design signal).
  - failed_count + glossary_active: threaded from the engine result.
  - proxy entities: scanner is robust (0 on synthetic; real detection needs real corpus).

Run:  python tests/test_telemetry.py
"""
from __future__ import annotations
import sys
from pathlib import Path

import ezdxf

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "_test_stubs"))

from cadlingua import telemetry  # noqa: E402
from tests.headless_dryrun import make_engine  # noqa: E402

OUT = ROOT / "output" / "telemetry"
OUT.mkdir(parents=True, exist_ok=True)
CORPUS = ROOT / "demo_corpus"


def test_anonymous_block_surfaced():
    """Engine skips '*'-block text silently; telemetry must count it."""
    f = CORPUS / "demo_trust_edgecases.dxf"
    assert f.exists(), "run make_demo_corpus.py first"
    # engine run (mock) — the *D block text is NOT translated (silent skip)
    engine = make_engine("DE")
    engine.translate_document(f, OUT / "tel_anon_DE.dxf")
    # telemetry scan of the SOURCE catches what the engine swallowed
    scan = telemetry.scan_doc(f)
    assert scan["anonymous_block_text_count"] >= 1, scan
    print(f"  [ok] anonymous_block_text_count={scan['anonymous_block_text_count']} "
          f"(engine translated={engine.translated_count}, but the *D-block text was silent)")


def test_gdt_lossy_counted():
    """MTEXT \\S stack fractions are counted (GD&T lossy-by-design)."""
    doc = ezdxf.new(dxfversion="R2018", setup=True)
    doc.modelspace().add_mtext(r"TOL \S+0.1^-0.1; mm", dxfattribs={"char_height": 2.5})
    p = OUT / "tel_gdt.dxf"
    doc.saveas(str(p))
    scan = telemetry.scan_doc(p)
    assert scan["gdt_lossy_count"] >= 1, scan
    print(f"  [ok] gdt_lossy_count={scan['gdt_lossy_count']}")


def test_proxy_scan_robust():
    """Scanner returns 0 on a proxy-free synthetic doc without crashing."""
    f = CORPUS / "demo_piece.dxf"
    scan = telemetry.scan_doc(f)
    assert scan["proxy_entity_count"] == 0, scan
    print(f"  [ok] proxy_entity_count={scan['proxy_entity_count']} (synthetic; real corpus may differ)")


def test_build_telemetry_threads_engine_counters():
    """failed_count + glossary_active come from the engine result; any_silent_risk fires."""
    fake_result = {"translated_count": 6, "skipped_count": 5, "failed_count": 2, "glossary_active": True}
    tel = telemetry.build_telemetry(fake_result, CORPUS / "demo_trust_edgecases.dxf")
    assert tel["failed_count"] == 2, tel
    assert tel["glossary_active"] is True, tel
    assert tel["any_silent_risk"] is True, tel  # failed_count>0 OR anon-block>0
    print(f"  [ok] build_telemetry: failed={tel['failed_count']} glossary_active={tel['glossary_active']} "
          f"anon={tel['anonymous_block_text_count']} any_silent_risk={tel['any_silent_risk']}")


TESTS = [
    ("anonymous block surfaced", test_anonymous_block_surfaced),
    ("gdt lossy counted", test_gdt_lossy_counted),
    ("proxy scan robust", test_proxy_scan_robust),
    ("build_telemetry threads counters", test_build_telemetry_threads_engine_counters),
]


def main() -> int:
    passed = failed = 0
    for name, fn in TESTS:
        try:
            fn()
            passed += 1
        except Exception as e:
            print(f"  [FAIL] {name}: {e!r}")
            failed += 1
    print(f"\nTelemetry: {passed}/{passed + failed} passed.")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
