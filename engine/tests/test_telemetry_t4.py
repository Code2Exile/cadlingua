#!/usr/bin/env python3
"""Telemetry shaping: tier/coverage verdict/safety + two regression fixes.

Separate from test_telemetry.py (don't risk its green). telemetry.py imports only
ezdxf, so no deepl stub needed.

Run:  python tests/test_telemetry_t4.py   (from engine/)
"""
from __future__ import annotations

import sys
from pathlib import Path

import ezdxf

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from cadlingua import telemetry as tel  # noqa: E402
from cadlingua.manifest import coverage  # noqa: E402

_fail = []


def check(name, cond, detail=""):
    print(f"  {'PASS' if cond else 'FAIL'}  {name}" + ("" if cond else f"  {detail}"))
    if not cond:
        _fail.append(name)


def test_classify_tier():
    for m in ("A", "C", "H", "I", "SAFETY"):
        check(f"tier0 {m}", tel.classify_tier(m) == 0)
    for m in ("D", "E", "F", "J"):
        check(f"tier1 {m}", tel.classify_tier(m) == 1)
    check("tier2 other", tel.classify_tier("Z") == 2)


def _counts(translated=0, preserved=0, failed=0, unsupported=0, needs_review=0):
    return {"translated": translated, "preserved": preserved, "failed": failed,
            "unsupported": unsupported, "needs_review": needs_review,
            "total": translated + preserved + failed + unsupported + needs_review}


def test_coverage_is_a_verdict_not_a_ratio():
    """The completeness ratio is gone (it left out what was skipped and read 1.0 for an empty
    drawing). The verdict is never "complete" with a loss, a doubt or unknown coverage."""
    check("no completeness ratio left", not hasattr(tel, "completeness"))
    check("no build_telemetry left", not hasattr(tel, "build_telemetry"))
    check("all translated or preserved", coverage(_counts(translated=10, preserved=4)) == "complete")
    check("a failed label", coverage(_counts(translated=8, failed=2)) == "incomplete")
    check("an unsupported label", coverage(_counts(translated=5, unsupported=1)) == "incomplete")
    check("a label to review", coverage(_counts(translated=5, needs_review=1)) == "needs_review")
    check("loss wins over review", coverage(_counts(failed=1, needs_review=3)) == "incomplete")
    check("empty drawing is not complete", coverage(_counts()) == "no_labels")
    check("no inventory", coverage(None) == "unknown")
    check("unreadable entity", coverage(_counts(translated=5, unsupported=1), unreadable=1) == "unknown")


def test_is_safety_text():
    for s in ("PELIGRO ALTA TENSIÓN", "NO PASAR", "DANGER", "GEFAHR", "WARNING: HOT", "KEEP OUT"):
        check(f"safety+ {s!r}", tel.is_safety_text(s) is True)
    for s in ("10 mm", "NO.", "COOLING FAN", "nominal pressure", "", None, "Ø12"):
        check(f"safety- {s!r}", tel.is_safety_text(s) is False)


def test_bugfix_anon_excludes_layout_blocks():
    """Fix: modelspace/paperspace must NOT count as anonymous-block text."""
    doc = ezdxf.new("R2010")
    msp = doc.modelspace()
    msp.add_text("BOMBA").set_placement((0, 0))
    msp.add_text("PLANO").set_placement((1, 1))  # 2 modelspace texts that must NOT be counted
    blk = doc.blocks.new("*T7")                   # an anonymous block the engine does not translate
    blk.add_text("INSIDE_ANON")
    scan = tel.scan_doc(doc)
    check("anon counts only the *U block, not modelspace",
          scan["anonymous_block_text_count"] == 1, f"got {scan['anonymous_block_text_count']}")


def test_bugfix_gdt_catches_all_stack_forms():
    """Fix: ^, / and # divisor forms are all stack fractions."""
    doc = ezdxf.new("R2010")
    msp = doc.modelspace()
    m = msp.add_mtext("")
    m.text = r"\S1^2; and \S3/4; and \S5#6;"     # three stacks, three divisor chars
    scan = tel.scan_doc(doc)
    check("gdt catches ^ / # (3)", scan["gdt_lossy_count"] == 3, f"got {scan['gdt_lossy_count']}")


def main():
    for t in (test_classify_tier, test_coverage_is_a_verdict_not_a_ratio, test_is_safety_text,
              test_bugfix_anon_excludes_layout_blocks, test_bugfix_gdt_catches_all_stack_forms):
        print(f"\n[{t.__name__}]")
        t()
    print("\n" + "-" * 50)
    if _fail:
        print(f"FAILED: {len(_fail)} -> {_fail}")
        return 1
    print("ALL TELEMETRY-SHAPING TESTS PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
