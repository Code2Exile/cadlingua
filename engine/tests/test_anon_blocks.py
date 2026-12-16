#!/usr/bin/env python3
"""Text in anonymous blocks: `*U` is translated, `*T` / `*D` stay counted as a gap.

Regression for the "counted, not translated" limitation. Runs the real engine with the demo
translator (no key, no network) over the public corpus and checks, before vs after:
  - the `*U` text is marked, and not counted as a gap any more;
  - a block shared by two INSERTs is translated once (no doubled prefix);
  - the same number of entities of each type in every block and in modelspace;
  - an AutoCAD table (`*T`) and a dimension block (`*D`) are left untouched and still counted.

Run:  python engine/tests/test_anon_blocks.py
"""
from __future__ import annotations

import sys
import tempfile
from collections import Counter
from pathlib import Path

import ezdxf

ROOT = Path(__file__).resolve().parents[1]
CORPUS = ROOT.parent / "public_corpus"
sys.path.insert(0, str(ROOT))

from cadlingua import telemetry  # noqa: E402
from cadlingua.demo import DemoTranslator  # noqa: E402
from cadlingua.engines.dxf_translator import DWGDXFTranslator  # noqa: E402


def _run(src: Path, out: Path) -> None:
    engine = DWGDXFTranslator({"deepl_api_key": "demo", "target_lang": "DE", "source_lang": "ES",
                               "use_glossaries": False, "disable_langdetect": True})
    engine.translator = DemoTranslator()
    engine.translate_document(src, out)


def _shape(doc) -> dict[str, Counter]:
    shape = {b.name: Counter(e.dxftype() for e in b) for b in doc.blocks}
    shape["<modelspace>"] = Counter(e.dxftype() for e in doc.modelspace())
    return shape


def _texts(block) -> list[str]:
    return [e.dxf.text if e.dxftype() in ("TEXT", "ATTDEF") else e.text
            for e in block if e.dxftype() in ("TEXT", "MTEXT", "ATTDEF")]


def test_u_block_translated_once_and_geometry_intact():
    src = CORPUS / "demo_anonblock_es.dxf"
    before = ezdxf.readfile(str(src))
    assert len(before.modelspace().query('INSERT[name=="*U1"]')) >= 1
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "o.dxf"
        _run(src, out)
        after = ezdxf.readfile(str(out))
    assert _texts(before.blocks.get("*U1")) == ["TUBERÍA ELÉCTRICA"]
    assert _texts(after.blocks.get("*U1")) == ["[DE] TUBERÍA ELÉCTRICA"], _texts(after.blocks.get("*U1"))
    assert _shape(before) == _shape(after), (_shape(before), _shape(after))
    assert telemetry.scan_doc(src)["anonymous_block_text_count"] == 0
    print("  [PASS] *U text translated once, same entities per type in every block and modelspace, not a gap")


def test_shared_u_block_not_doubled():
    doc = ezdxf.new("R2010")
    msp = doc.modelspace()
    blk = doc.blocks.new("*U5")
    blk.add_text("BOMBA DE AGUA")
    for x in (0, 10, 20):
        msp.add_blockref("*U5", (x, 0))
    with tempfile.TemporaryDirectory() as tmp:
        src, out = Path(tmp) / "i.dxf", Path(tmp) / "o.dxf"
        doc.saveas(str(src))
        _run(src, out)
        after = ezdxf.readfile(str(out))
    assert _texts(after.blocks.get("*U5")) == ["[DE] BOMBA DE AGUA"], _texts(after.blocks.get("*U5"))
    assert len(after.modelspace().query("INSERT")) == 3
    print("  [PASS] block shared by 3 INSERTs: one translation, no doubled prefix")


def test_table_and_dimension_blocks_stay_counted_and_untouched():
    for name, minimum in (("acad_table_simple.dxf", 7), ("dimension_in_block.dxf", 2)):
        src = CORPUS / "ezdxf_mit" / name
        before = ezdxf.readfile(str(src))
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "o.dxf"
            _run(src, out)
            after = ezdxf.readfile(str(out))
        for b in before.blocks:
            if b.name.startswith(("*T", "*D")):
                assert _texts(b) == _texts(after.blocks.get(b.name)), (name, b.name)
        assert _shape(before) == _shape(after), name
        counted = telemetry.scan_doc(src)["anonymous_block_text_count"]
        assert counted == minimum, (name, counted)
    print("  [PASS] *T table and *D dimension blocks untouched and still counted (7, 2)")


if __name__ == "__main__":
    import traceback
    tests = [test_u_block_translated_once_and_geometry_intact, test_shared_u_block_not_doubled,
             test_table_and_dimension_blocks_stay_counted_and_untouched]
    failed = 0
    for fn in tests:
        try:
            fn()
        except Exception as e:
            failed += 1
            print(f"  [FAIL] {fn.__name__}: {e}")
            traceback.print_exc(limit=3)
    print(f"\nanon-blocks: {len(tests) - failed}/{len(tests)} passed.")
    sys.exit(1 if failed else 0)
