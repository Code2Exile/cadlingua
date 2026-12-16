#!/usr/bin/env python3
"""Telemetry shaping: tier/completeness/safety + two regression fixes.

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


def test_completeness():
    check("all ok", tel.completeness(10, 0, 0, 0) == 1.0)
    check("partial", tel.completeness(8, 2, 0, 0) == 0.8)
    check("proxy+anon drag", tel.completeness(5, 0, 3, 2) == 0.5)
    check("none translatable", tel.completeness(0, 0, 0, 0) == 1.0)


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


def test_build_telemetry_adds_completeness():
    doc = ezdxf.new("R2010")
    doc.modelspace().add_text("X").set_placement((0, 0))
    tlm = tel.build_telemetry(
        {"translated_count": 8, "skipped_count": 4, "failed_count": 2, "glossary_active": True},
        doc,
    )
    check("completeness present", "completeness" in tlm)
    check("completeness value", tlm["completeness"] == round(8 / (8 + 2 + tlm["proxy_entity_count"] + tlm["anonymous_block_text_count"]), 4),
          f"got {tlm['completeness']}")
    check("any_silent_risk on failures", tlm["any_silent_risk"] is True)


def main():
    for t in (test_classify_tier, test_completeness, test_is_safety_text,
              test_bugfix_anon_excludes_layout_blocks, test_bugfix_gdt_catches_all_stack_forms,
              test_build_telemetry_adds_completeness):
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
