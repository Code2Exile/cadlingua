#!/usr/bin/env python3
"""One walk, one inventory: the engine and the telemetry see the same labels, each with a state.

  - On every corpus drawing, the labels the engine reports are exactly the slots an independent
    walk of the input finds, and the legacy gap counters are the ones of that same walk.
  - A drawing with every kind of text holder (model space, a paper-space layout, a named block,
    an attribute of an insert nested in a block, `*U` / `*T` / `*D` blocks, DIMENSION in a layout
    and in a block, MULTILEADER, TOLERANCE, a proxy entity, an entity type nobody handles) gets
    one record per label with the expected state and reason, and the saved file holds exactly
    the `final` text of each record.
  - No label is left without a state, and the counts add up.

Runs the real engine with the demo translator (no key, no network).

Run:  python engine/tests/test_inventory.py
"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

import ezdxf
from ezdxf.math import Vec2

ROOT = Path(__file__).resolve().parents[1]
REPO = ROOT.parent
sys.path.insert(0, str(ROOT))

from cadlingua import telemetry  # noqa: E402
from cadlingua.demo import DemoTranslator  # noqa: E402
from cadlingua.engines.dxf_translator import DWGDXFTranslator  # noqa: E402
from cadlingua.inventory import Inventory  # noqa: E402
from cadlingua.manifest import STATES  # noqa: E402

CORPUS = sorted([*(REPO / "public_corpus").rglob("*.dxf"), *(ROOT / "demo_corpus").glob("*.dxf")])


def make_engine(source: str = "ES", translator=None) -> DWGDXFTranslator:
    engine = DWGDXFTranslator({"deepl_api_key": "demo", "target_lang": "DE", "source_lang": source,
                               "use_glossaries": False, "disable_langdetect": True, "demo": True})
    engine.translator = translator or DemoTranslator()
    return engine


def build_everything(path: Path) -> None:
    """A drawing with every kind of text holder the inventory knows, written to `path`."""
    doc = ezdxf.new("R2018", setup=True)
    msp = doc.modelspace()
    for i, text in enumerate(["BOMBA DE AGUA", "Ø12", "NO", "EJE", "Nº 5", "%%UTITULO PRINCIPAL",
                              "PELIGRO ALTA TENSION", "A-02"]):
        msp.add_text(text).set_placement((0, 10 * i))
    msp.add_mtext("GIRO 27\\U+00B0", dxfattribs={"char_height": 2.5, "insert": (50, 20)})
    msp.add_mtext("AJUSTE \\SH7^h6; mm", dxfattribs={"char_height": 2.5, "insert": (50, 0)})
    doc.layout("Layout1").add_text("LISTA DE MATERIALES").set_placement((5, 5))

    named = doc.blocks.new("NAMED")
    named.add_text("VALVULA DE CIERRE")
    named.add_attdef("TAG1", (0, 0), text="DEPOSITO DE ACEITE")
    named.add_linear_dim(base=(0, 5), p1=(0, 0), p2=(4, 0), text="ANCHO <>").render()
    outer = doc.blocks.new("OUTER")
    nested = outer.add_blockref("NAMED", (0, 0))
    nested.add_auto_attribs({"TAG1": "CONDUCTO DE AIRE"})
    msp.add_blockref("OUTER", (100, 0))

    doc.blocks.new("*U1").add_text("TUBERIA ELECTRICA")
    msp.add_blockref("*U1", (0, 100))
    table = doc.blocks.new("*T9")
    table.add_mtext("Titulo de la tabla")
    table.add_mtext("12")

    msp.add_linear_dim(base=(0, 5), p1=(0, 0), p2=(10, 0), text="LONGITUD <>").render()
    msp.add_linear_dim(base=(0, 25), p1=(0, 20), p2=(10, 20)).render()      # measurement only

    leader = msp.add_multileader_mtext("Standard")
    leader.set_content("TUBERIA DE ENTRADA DE AGUA")
    leader.add_leader_line(ezdxf.render.ConnectionSide.left, [Vec2(-20, -15)])
    leader.build(insert=Vec2(5, 0))
    msp.new_entity("TOLERANCE", {"content": "{\\Fgdt;j}%%v{\\Fgdt;n}0.05%%vA", "insert": (0, 0)})
    doc.saveas(str(path))

    # ezdxf cannot create these two, so they are written into the ENTITIES section by hand:
    # a proxy entity (its text cannot be read) and an entity type the engine does not handle.
    owner = doc.modelspace().block_record_handle
    extra = (f"  0\nACAD_PROXY_ENTITY\n  5\nFFF1\n330\n{owner}\n100\nAcDbEntity\n  8\nPROXYLAYER\n"
             "100\nAcDbProxyEntity\n 90\n498\n 91\n500\n 95\n0\n 70\n0\n"
             f"  0\nRTEXT\n  5\nFFF2\n330\n{owner}\n100\nAcDbEntity\n  8\n0\n100\nRText\n"
             " 10\n0.0\n 20\n0.0\n 30\n0.0\n 40\n2.5\n  1\nNOTA EXTERNA DE MONTAJE\n")
    raw = path.read_text(encoding="utf-8")
    end = raw.index("  0\nENDSEC", raw.index("\nENTITIES\n"))
    path.write_text(raw[:end] + extra + raw[end:], encoding="utf-8")


# (entity type, original text) -> (container, state, reason, final text)
EVERYTHING = {
    ("TEXT", "BOMBA DE AGUA"): ("layout:Model", "translated", "translated", "[DE] BOMBA DE AGUA"),
    ("TEXT", "Ø12"): ("layout:Model", "preserved", "dimension_or_number", "Ø12"),
    ("TEXT", "NO"): ("layout:Model", "needs_review", "two_letter_label", "NO"),
    ("TEXT", "EJE"): ("layout:Model", "needs_review", "short_uppercase_word", "EJE"),
    ("TEXT", "Nº 5"): ("layout:Model", "needs_review", "short_label", "Nº 5"),
    ("TEXT", "A-02"): ("layout:Model", "preserved", "mostly_digits", "A-02"),
    ("MTEXT", "GIRO 27\\U+00B0"): ("layout:Model", "translated", "translated", "[DE] GIRO 27°"),
    ("TEXT", "%%UTITULO PRINCIPAL"): ("layout:Model", "needs_review", "cad_escape_with_text",
                                      "%%UTITULO PRINCIPAL"),
    ("TEXT", "PELIGRO ALTA TENSION"): ("layout:Model", "needs_review", "safety_text",
                                       "[DE] PELIGRO ALTA TENSION"),
    ("MTEXT", "AJUSTE \\SH7^h6; mm"): ("layout:Model", "needs_review", "stacked_tolerance_flattened",
                                       "[DE] AJUSTE H7/h6 mm"),
    ("TEXT", "LISTA DE MATERIALES"): ("layout:Layout1", "translated", "translated",
                                      "[DE] LISTA DE MATERIALES"),
    ("TEXT", "VALVULA DE CIERRE"): ("block:NAMED", "translated", "translated", "[DE] VALVULA DE CIERRE"),
    ("ATTDEF", "DEPOSITO DE ACEITE"): ("block:NAMED", "translated", "translated",
                                       "[DE] DEPOSITO DE ACEITE"),
    ("DIMENSION", "ANCHO <>"): ("block:NAMED", "needs_review", "dimension_block_not_regenerated",
                                "[DE] ANCHO <>"),
    ("ATTRIB", "CONDUCTO DE AIRE"): ("block:OUTER", "translated", "translated", "[DE] CONDUCTO DE AIRE"),
    ("TEXT", "TUBERIA ELECTRICA"): ("block:*U1", "needs_review", "anonymous_u_block",
                                    "[DE] TUBERIA ELECTRICA"),
    ("MTEXT", "Titulo de la tabla"): ("block:*T9", "unsupported", "table_render_cache",
                                      "Titulo de la tabla"),
    ("MTEXT", "12"): ("block:*T9", "preserved", "dimension_or_number", "12"),
    ("DIMENSION", "LONGITUD <>"): ("layout:Model", "needs_review", "dimension_block_not_regenerated",
                                   "[DE] LONGITUD <>"),
    ("MULTILEADER", "TUBERIA DE ENTRADA DE AGUA"): ("layout:Model", "needs_review",
                                                    "multileader_unverified",
                                                    "[DE] TUBERIA DE ENTRADA DE AGUA"),
    ("TOLERANCE", "{\\Fgdt;j}%%v{\\Fgdt;n}0.05%%vA"): ("layout:Model", "preserved", "gdt_frame",
                                                      "{\\Fgdt;j}%%v{\\Fgdt;n}0.05%%vA"),
    ("ACAD_PROXY_ENTITY", None): ("layout:Model", "unsupported", "proxy_entity", None),
    ("RTEXT", "NOTA EXTERNA DE MONTAJE"): ("layout:Model", "unsupported", "unhandled_entity_type",
                                           "NOTA EXTERNA DE MONTAJE"),
}


def test_engine_and_telemetry_share_one_inventory():
    for src in CORPUS:
        independent = Inventory(ezdxf.readfile(str(src)))
        engine = make_engine("EN" if "web" in src.parts else "ES")
        with tempfile.TemporaryDirectory() as tmp:
            engine.translate_document(src, Path(tmp) / "o.dxf")
        assert [r.key for r in engine.records] == [s.key for s in independent.slots], src.name
        scan = telemetry.scan_doc(src)
        assert engine.gap_counters == {k: scan[k] for k in engine.gap_counters}, src.name
        assert engine.manifest["entities_scanned"] == independent.entity_count, src.name
    print(f"  [PASS] {len(CORPUS)} corpus drawings: engine records == independent walk, same gap counters")


def test_every_label_has_exactly_one_state():
    seen = 0
    for src in CORPUS:
        engine = make_engine("EN" if "web" in src.parts else "ES")
        with tempfile.TemporaryDirectory() as tmp:
            engine.translate_document(src, Path(tmp) / "o.dxf")
        manifest = engine.manifest
        for label in manifest["labels"]:
            assert label["state"] in STATES, (src.name, label)
            assert label["reason"], (src.name, label)
            assert label["handle"] and label["container"] and label["entity_type"], (src.name, label)
            seen += 1
        counts = manifest["counts"]
        assert counts["total"] == len(manifest["labels"]) == sum(counts[s] for s in STATES), src.name
        legacy = engine.translated_count + engine.skipped_count + engine.failed_count
        assert legacy <= counts["total"], (src.name, legacy, counts)
    print(f"  [PASS] {seen} labels in {len(CORPUS)} drawings: each has one state and a reason; counts add up")


def test_every_kind_of_text_holder_gets_the_expected_state():
    with tempfile.TemporaryDirectory() as tmp:
        src, out = Path(tmp) / "everything.dxf", Path(tmp) / "everything_DE.dxf"
        build_everything(src)
        engine = make_engine()
        engine.translate_document(src, out)
        manifest = engine.manifest
        got = {(label["entity_type"], label["original"]): (label["container"], label["state"],
                                                           label["reason"], label["final"])
               for label in manifest["labels"]}
        # The *D render blocks are numbered by ezdxf; check them by content instead of by name.
        caches = {k: v for k, v in got.items() if v[0].startswith("block:*D")}
        rest = {k: v for k, v in got.items() if k not in caches}
        assert rest == EVERYTHING, {k: (rest.get(k), EVERYTHING.get(k))
                                    for k in set(rest) | set(EVERYTHING) if rest.get(k) != EVERYTHING.get(k)}
        stale = sorted((k[1], v[1], v[2]) for k, v in caches.items())
        # (ezdxf's default dimension style draws the measurement in other units: 10 -> "1000")
        assert stale == [("1000", "preserved", "dimension_or_number"),
                         ("ANCHO 400", "unsupported", "dimension_render_cache"),
                         ("LONGITUD 1000", "unsupported", "dimension_render_cache")], stale
        assert len(manifest["labels"]) == len(EVERYTHING) + 3
        assert manifest["dimensions_without_override"] == 1
        assert manifest["unreadable_entities"] == 1 and manifest["coverage"] == "unknown", manifest["coverage"]
        assert manifest["safety_labels"] == 1
        nested = next(l for l in manifest["labels"] if l["entity_type"] == "ATTRIB")
        assert nested["owner_handle"], nested          # the INSERT nested inside block OUTER

        # The saved drawing holds exactly the `final` text of every record.
        saved = Inventory(ezdxf.readfile(str(out))).texts()
        for label in manifest["labels"]:
            assert saved[(label["handle"], label["field"])] == label["final"], label
        assert len(saved) == len(manifest["labels"])
    print(f"  [PASS] {len(manifest['labels'])} labels across layouts, blocks, nested attribute, *U/*T/*D, "
          "DIMENSION, MULTILEADER, TOLERANCE, proxy, unknown type: expected state, reason and saved text")


def test_proxy_objects_outside_the_blocks_are_named_in_the_manifest():
    """A proxy object in the OBJECTS section was counted (proxy_entity_count) but had no record:
    the counter named something the manifest did not show."""
    with tempfile.TemporaryDirectory() as tmp:
        src, out = Path(tmp) / "in.dxf", Path(tmp) / "out.dxf"
        doc = ezdxf.new("R2018", setup=True)
        doc.modelspace().add_text("BOMBA DE AGUA")
        doc.saveas(str(src))
        owner = doc.rootdict.dxf.handle
        extra = (f"  0\nACAD_PROXY_OBJECT\n  5\nFFF3\n330\n{owner}\n100\nAcDbProxyObject\n"
                 " 90\n499\n 91\n500\n 95\n0\n 70\n0\n")
        raw = src.read_text(encoding="utf-8")
        end = raw.index("  0\nENDSEC", raw.index("\nOBJECTS\n"))
        src.write_text(raw[:end] + extra + raw[end:], encoding="utf-8")

        engine = make_engine()
        engine.translate_document(src, out)
        manifest = engine.manifest
        assert engine.gap_counters["proxy_entity_count"] == 1, engine.gap_counters
        assert manifest["unreadable_objects"] == [{"handle": "FFF3", "type": "ACAD_PROXY_OBJECT"}], manifest["unreadable_objects"]
        # it is not a label: one label, translated, and the verdict does not change
        assert manifest["counts"]["total"] == 1 and manifest["coverage"] == "complete", manifest["counts"]
        assert manifest["validation"]["status"] == "passed"
    print("  [PASS] proxy object in OBJECTS: counted and named in unreadable_objects (handle FFF3); "
          "not a label, coverage unchanged")


if __name__ == "__main__":
    import traceback
    tests = [test_engine_and_telemetry_share_one_inventory, test_every_label_has_exactly_one_state,
             test_proxy_objects_outside_the_blocks_are_named_in_the_manifest,
             test_every_kind_of_text_holder_gets_the_expected_state]
    failed = 0
    for fn in tests:
        try:
            fn()
        except Exception as e:
            failed += 1
            print(f"  [FAIL] {fn.__name__}: {e}")
            traceback.print_exc(limit=3)
    print(f"\ninventory: {len(tests) - failed}/{len(tests)} passed.")
    sys.exit(1 if failed else 0)
