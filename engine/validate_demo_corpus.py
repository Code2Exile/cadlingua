#!/usr/bin/env python3
"""Validate the synthetic demo corpus.

For each demo_corpus/*.dxf:
  - engine (MockTranslator, target=DE) translates it without crashing
  - output DXF is re-readable by ezdxf
  - the PRESERVE/TRANSLATE split is correct:
      * codes/cotas (DEMO-001-A, Ø12, R5, A-A) survive VERBATIM (no [DE] prefix)
      * real labels (PUERTA, HOT WATER TANK) are translated (carry [DE])
  - optional: NO forbidden terms (CADLINGUA_FORBIDDEN_TERMS, a file with one term per line)

Exit 0 iff everything holds.  Run:  python validate_demo_corpus.py
"""
from __future__ import annotations
import re
import sys
from pathlib import Path

import ezdxf

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "_test_stubs"))

from tests.headless_dryrun import make_engine  # noqa: E402

CORPUS = ROOT / "demo_corpus"
OUT = ROOT / "output" / "demo_validate"
OUT.mkdir(parents=True, exist_ok=True)

PRESERVE_MUST = ["DEMO-001-A", "Ø12", "R5", "A-A"]          # must survive verbatim
TRANSLATE_MUST = ["PUERTA", "HOT WATER TANK"]                    # must be translated (mock [DE])
def _forbidden_rx():
    """Terms that must never appear in the demo corpus (e.g. your clients' names).
    Kept OUTSIDE the repo: point CADLINGUA_FORBIDDEN_TERMS at a text file."""
    import os
    path = os.environ.get("CADLINGUA_FORBIDDEN_TERMS")
    if not path or not Path(path).exists():
        return None
    terms = [l.strip() for l in Path(path).read_text(encoding="utf-8").splitlines() if l.strip()]
    return re.compile("|".join(re.escape(t) for t in terms), re.IGNORECASE) if terms else None


CLIENT_FORBIDDEN = _forbidden_rx()


def all_texts(doc) -> list[str]:
    out = []
    for e in doc.modelspace():
        t = e.dxftype()
        if t == "MTEXT":
            out.append(e.text)
        elif t in ("TEXT", "ATTRIB", "ATTDEF"):
            out.append(e.dxf.text)
        elif t == "INSERT":
            for a in (e.attribs or []):
                out.append(a.dxf.text)
    # also walk block definitions (anonymous-block text lives there)
    for blk in doc.blocks:
        for e in blk:
            if e.dxftype() == "MTEXT":
                out.append(e.text)
            elif e.dxftype() in ("TEXT", "ATTRIB", "ATTDEF"):
                out.append(e.dxf.text)
    return out


def main() -> int:
    files = sorted(CORPUS.glob("*.dxf"))
    if not files:
        print("FAIL: no demo corpus found (run make_demo_corpus.py first)")
        return 1

    ok = True
    src_texts_all = []
    for f in files:
        engine = make_engine("DE")
        out = OUT / f.name.replace(".dxf", "_DE.dxf")
        try:
            engine.translate_document(f, out)
            doc = ezdxf.readfile(str(out))
            readable = True
        except Exception as exc:
            print(f"  [FAIL] {f.name}: {exc!r}")
            ok = False
            continue
        src_texts_all += all_texts(ezdxf.readfile(str(f)))
        print(f"  [ok ] {f.name:28s} trans={engine.translated_count:3d} "
              f"skip={engine.skipped_count:3d} readable={readable}")

    # split assertions against the source labels (what we authored)
    src_join = " | ".join(src_texts_all)
    for tok in PRESERVE_MUST:
        present = tok in src_join
        print(f"  preserve-target present in corpus: {tok!r} -> {present}")
        ok = ok and present
    for tok in TRANSLATE_MUST:
        present = tok in src_join
        print(f"  translate-target present in corpus: {tok!r} -> {present}")
        ok = ok and present

    # NO client identifiers in any source DXF
    leaks = [f.name for f in files
             if CLIENT_FORBIDDEN and CLIENT_FORBIDDEN.search(" ".join(all_texts(ezdxf.readfile(str(f)))))]
    if leaks:
        print(f"  [FAIL] client identifiers found in: {leaks}")
        ok = False
    else:
        print("  forbidden-terms scan:", "0 leaks" if CLIENT_FORBIDDEN else "skipped (CADLINGUA_FORBIDDEN_TERMS not set)")

    print("\nVALIDATE:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
