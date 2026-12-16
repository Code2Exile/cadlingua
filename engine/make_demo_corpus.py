#!/usr/bin/env python3
"""Generate a SYNTHETIC demo DXF corpus.

From-scratch DXFs (no real drawings) that exercise the main engine paths:

  - translatable TEXT/MTEXT/ATTRIB (ES + EN → DE)
  - cotas / codes to PRESERVE (Ø, R, M, ratios) + a FICTIONAL drawing code
    `DEMO-001-A` (NOT a real client drawing-code format)
  - MTEXT format codes (\\P paragraphs, \\F font, \\H height)
  - a German-overflow trigger (long label that grows in DE)
  - an AMGDT symbol-font case ({\\Famgdt|c0;qCONVEYOR...})  → _has_symbol_font path
  - a proxy/anonymous-block style case for the trust telemetry tests

Zero client identifiers. Run:  python make_demo_corpus.py  → demo_corpus/*.dxf
"""
from __future__ import annotations
import sys
from pathlib import Path

import ezdxf

OUT = Path(__file__).parent / "demo_corpus"
OUT.mkdir(parents=True, exist_ok=True)


def _doc():
    doc = ezdxf.new(dxfversion="R2018", setup=True)
    return doc, doc.modelspace()


def piece():
    """Basic piece drawing: translatable labels + cotas/code to preserve."""
    doc, msp = _doc()
    y = 0
    for txt in [
        "PUERTA",                 # ES → translate (Tür)
        "VALVULA DE MARIPOSA",    # ES → translate (Drosselklappe)
        "HOT WATER TANK",         # EN → translate (Warmwassertank)
        "DEMO-001-A",             # fictional drawing code → PRESERVE
        "Ø12",                    # cota → PRESERVE
        "R5", "M8", "1:50",       # cotas/ratio → PRESERVE
        "A-A",                    # section label → PRESERVE
        "PESO", "DE",             # cajetín short-words → translate (GEWICHT / VON)
    ]:
        msp.add_text(txt, dxfattribs={"height": 2.5, "insert": (0, y, 0)})
        y += 5
    doc.saveas(str(OUT / "demo_piece.dxf"))


def assembly_mtext():
    """MTEXT with format codes + multi-paragraph (tokenizer / H2 path)."""
    doc, msp = _doc()
    msp.add_mtext(
        r"{\fArial|b1;PUMP}\PCOOLING FAN\PCOLD WATER TANK",
        dxfattribs={"char_height": 2.5, "insert": (0, 0, 0)},
    )
    msp.add_mtext(
        r"\H1.5x;TEMPERATURE CONTROL DAMPERS",
        dxfattribs={"char_height": 2.5, "insert": (0, 10, 0)},
    )
    doc.saveas(str(OUT / "demo_assembly.dxf"))


def overflow():
    """A long label that grows ~30% in German → triggers _shrink_for_overflow."""
    doc, msp = _doc()
    msp.add_text(
        "MAINTENANCE UNIT FOR PNEUMATIC DOOR ACTUATOR",  # long EN → longer DE
        dxfattribs={"height": 2.5, "insert": (0, 0, 0)},
    )
    doc.saveas(str(OUT / "demo_overflow.dxf"))


def amgdt():
    """AMGDT symbol-font glyph prefix (Bug-A path: _has_symbol_font)."""
    doc, msp = _doc()
    msp.add_mtext(
        r"{\Famgdt|c0;qCONVEYOR\PLOADING\PPOSITION}",
        dxfattribs={"char_height": 2.5, "insert": (0, 0, 0)},
    )
    doc.saveas(str(OUT / "demo_amgdt.dxf"))


def trust_edgecases():
    """For telemetry tests: text inside an anonymous block (*D...) +
    a no-glossary-pair label. (Proxy entities can't be authored by ezdxf without
    the AutoCAD SDK; the telemetry tests simulate them separately.)"""
    doc, msp = _doc()
    # anonymous block whose name starts with '*' → engine skips it silently today
    blk = doc.blocks.new(name="*D_demo_anon")
    blk.add_text("EXHAUST HOOD", dxfattribs={"height": 2.5})
    msp.add_blockref("*D_demo_anon", insert=(0, 0, 0))
    # a normal translatable label too (so the file isn't empty of visible text)
    msp.add_text("CONTROL PANEL", dxfattribs={"height": 2.5, "insert": (0, 10, 0)})
    doc.saveas(str(OUT / "demo_trust_edgecases.dxf"))


def main() -> int:
    piece()
    assembly_mtext()
    overflow()
    amgdt()
    trust_edgecases()
    files = sorted(OUT.glob("*.dxf"))
    print(f"Wrote {len(files)} synthetic DXF(s) to {OUT}:")
    for f in files:
        print(f"  - {f.name}  ({f.stat().st_size} B)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
