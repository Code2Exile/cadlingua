#!/usr/bin/env python3
"""Trust-telemetry tests.

Proves the counters AFLORAN (surface) the silent failure modes:
  - anonymous-block text: the engine SKIPS it silently; telemetry COUNTS it.
  - GD&T \\S stack fractions: counted (lossy-by-design signal).
  - the engine's own gap counters are the ones of the telemetry scan (one shared walk),
    and the manifest names the label the engine could not write.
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


def test_engine_counters_come_from_the_shared_walk():
    """The engine's gap counters equal the scan's (one walk), and the manifest names the gap.

    Replaces the test of `build_telemetry`, which nothing called: the engine now carries the
    counters itself instead of a second scan of the file being merged in afterwards."""
    f = CORPUS / "demo_trust_edgecases.dxf"
    engine = make_engine("DE")
    engine.translate_document(f, OUT / "tel_shared_DE.dxf")
    scan = telemetry.scan_doc(f)
    assert engine.gap_counters == {k: scan[k] for k in engine.gap_counters}, (engine.gap_counters, scan)
    gaps = [l for l in engine.manifest["labels"] if l["state"] == "unsupported"]
    assert [(l["container"], l["original"], l["reason"]) for l in gaps] == [
        ("block:*D_demo_anon", "EXHAUST HOOD", "dimension_render_cache")], gaps
    assert engine.manifest["coverage"] == "incomplete", engine.manifest["coverage"]
    print(f"  [ok] engine gap counters == scan {engine.gap_counters}; manifest names the *D label, "
          f"coverage={engine.manifest['coverage']}")


TESTS = [
    ("anonymous block surfaced", test_anonymous_block_surfaced),
    ("gdt lossy counted", test_gdt_lossy_counted),
    ("proxy scan robust", test_proxy_scan_robust),
    ("engine counters come from the shared walk", test_engine_counters_come_from_the_shared_walk),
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
