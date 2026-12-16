"""
Render any DXF file to PNG using ezdxf's matplotlib backend.

Usage:
    python render_dxf_png.py <input.dxf> [output.png] [--dpi 200]

If output.png omitted: writes <input_basename>.png next to the script.
DPI default 200 — high enough for visual auto-check via Read multimodal.

Why this exists: reviewers (people or a multimodal model) need a visual of the result, not just text dumps. Reading text
preservation in CSV catches semantic errors but misses (a) MTEXT layout
breakage, (b) text overflow into adjacent geometry, (c) corrupted glyphs
from format-code regressions.

ezdxf matplotlib backend is pure-Python (matplotlib + ezdxf), no AutoCAD
required, deterministic output.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import ezdxf
from ezdxf.addons.drawing import RenderContext, Frontend
from ezdxf.addons.drawing.matplotlib import MatplotlibBackend
import matplotlib.pyplot as plt


def render(input_path: Path, output_path: Path, dpi: int = 200) -> Path:
    doc = ezdxf.readfile(str(input_path))
    msp = doc.modelspace()

    fig, ax = plt.subplots(figsize=(16, 11))
    ctx = RenderContext(doc)
    backend = MatplotlibBackend(ax)
    Frontend(ctx, backend).draw_layout(msp, finalize=True)

    fig.savefig(str(output_path), dpi=dpi, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    return output_path


def main() -> int:
    ap = argparse.ArgumentParser(description="DXF → PNG renderer")
    ap.add_argument("input", type=Path, help="input .dxf path")
    ap.add_argument("output", type=Path, nargs="?", default=None, help="output .png path (default: <input>.png)")
    ap.add_argument("--dpi", type=int, default=200)
    args = ap.parse_args()

    if not args.input.exists():
        print(f"ERROR: {args.input} not found", file=sys.stderr)
        return 1

    out = args.output or args.input.with_suffix(".png")
    print(f"[render] {args.input} -> {out} (dpi={args.dpi})")
    render(args.input, out, dpi=args.dpi)
    print(f"[render] OK ({out.stat().st_size // 1024} KB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
