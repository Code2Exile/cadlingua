"""Generate a synthetic public/demo corpus of engineering-style DXFs.

Every drawing is generated from scratch (no real projects, no client names, no keys).
Each file is crafted to exercise the engine + the trust
telemetry layer (engine/cadlingua/telemetry.py):

  - translatable Spanish labels (TECHO, PLANO, DETALLE, PUERTA…)  -> should translate
  - cotas / codes / scales (Ø12, R5, M8, 1:50, A-A)               -> should PRESERVE
  - GD&T stack fraction (\\SH7^h6;)                                -> gdt_lossy
  - safety callout (PELIGRO ALTA TENSIÓN)                          -> Tier-0 safety-text
  - long label (German-overflow candidate)                        -> German overflow
  - anonymous *U block with text                                  -> anon-block text

Run:  python public_corpus/make_public_corpus.py
"""
from __future__ import annotations

from pathlib import Path

import ezdxf

OUT = Path(__file__).resolve().parent
OUT.mkdir(parents=True, exist_ok=True)


def _piece_drawing() -> "ezdxf.document.Drawing":
    """A small piece drawing: Spanish labels + cotas + a GD&T tolerance stack."""
    doc = ezdxf.new("R2010", setup=True)
    msp = doc.modelspace()
    msp.add_text("CHAPA DE ACERO", dxfattribs={"height": 2.5}).set_placement((0, 20))
    msp.add_text("DETALLE A", dxfattribs={"height": 2.5}).set_placement((0, 16))
    msp.add_text("Ø12", dxfattribs={"height": 2.5}).set_placement((0, 12))       # preserve
    msp.add_text("R5", dxfattribs={"height": 2.5}).set_placement((0, 8))          # preserve
    msp.add_text("ESC. 1:50", dxfattribs={"height": 2.5}).set_placement((0, 4))   # preserve
    m = msp.add_mtext("", dxfattribs={"char_height": 2.5})
    m.text = r"AJUSTE \SH7^h6; mm"   # GD&T stack -> gdt_lossy_count
    m.set_location((0, 0))
    return doc


def _assembly_drawing() -> "ezdxf.document.Drawing":
    """Assembly: long German-overflow candidate + safety callout + a drawing-code label."""
    doc = ezdxf.new("R2010", setup=True)
    msp = doc.modelspace()
    msp.add_text("CONJUNTO PUERTA DE CARGA", dxfattribs={"height": 2.5}).set_placement((0, 24))
    msp.add_text("VENTILACIÓN DE LA SALA DE MONTAJE", dxfattribs={"height": 2.5}).set_placement((0, 20))
    msp.add_text("PELIGRO ALTA TENSIÓN", dxfattribs={"height": 3.0}).set_placement((0, 16))  # Tier-0
    msp.add_text("NO PASAR", dxfattribs={"height": 3.0}).set_placement((0, 12))               # Tier-0
    msp.add_text("SAMPLE-042-XY", dxfattribs={"height": 2.5}).set_placement((0, 8))         # code-like (synthetic)
    msp.add_text("VISTA A-A", dxfattribs={"height": 2.5}).set_placement((0, 4))                # section -> preserve
    return doc


def _anon_block_drawing() -> "ezdxf.document.Drawing":
    """A drawing with text inside an anonymous (*U) block — exercises the anonymous-block tally."""
    doc = ezdxf.new("R2010", setup=True)
    msp = doc.modelspace()
    msp.add_text("PLANO GENERAL", dxfattribs={"height": 2.5}).set_placement((0, 8))
    try:
        blk = doc.blocks.new("*U1")
        blk.add_text("TUBERÍA ELÉCTRICA")   # anon-block text (engine skips; telemetry tallies)
        msp.add_blockref("*U1", (10, 10))
    except Exception:
        # if ezdxf rejects the '*' name, the file is still valid (Spanish label present)
        pass
    return doc


CORPUS = {
    "demo_piece_es.dxf": _piece_drawing,
    "demo_assembly_es.dxf": _assembly_drawing,
    "demo_anonblock_es.dxf": _anon_block_drawing,
}


def main() -> int:
    written = []
    for name, factory in CORPUS.items():
        path = OUT / name
        factory().saveas(str(path))
        written.append(path.name)
        print(f"  wrote {path.name}")
    print(f"\nGenerated {len(written)} synthetic demo DXFs in {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
