#!/usr/bin/env python3
"""Postconditions before delivery: the validator passes clean runs and JUMPS on bad ones.

Clean: every corpus drawing and the everything-drawing pass the five checks and are delivered.

Controls (a check that never fails proves nothing):
  - a translator that changes a number inside the label it translates: that label is not written
    (state `failed`, the original stays) and the drawing is still delivered;
  - a translator that reaches into the drawing and touches a dimension label it was never given:
    delivery REJECTED, no file under the requested name, the manifest names the handle;
  - a translator that moves an entity: REJECTED by the geometry check;
  - a save that writes something else than what was validated: REJECTED by the saved-file check;
  - `validate()` fed by hand: an undeclared MTEXT height change, an added entity, a label
    without a record and a leftover protection tag are each caught by the check they belong to.

Run:  python engine/tests/test_postconditions.py
"""
from __future__ import annotations

import sys
import tempfile
from collections import Counter
from pathlib import Path

import ezdxf

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from cadlingua.demo import DemoResult, DemoTranslator  # noqa: E402
from cadlingua.inventory import Inventory  # noqa: E402
from cadlingua.manifest import LabelRecord  # noqa: E402
from cadlingua.postconditions import (CHECKS, DeliveryRejected, _decode_code_points,  # noqa: E402
                                      protected_tokens, validate)
from test_inventory import CORPUS, build_everything, make_engine  # noqa: E402


def _drawing(path: Path) -> None:
    doc = ezdxf.new("R2018", setup=True)
    msp = doc.modelspace()
    for i, text in enumerate(["PASO 250 ENTRE EJES", "BOMBA DE AGUA", "R5", "CAUDAL 5 m3/h NOMINAL",
                              "TAPA DE REGISTRO"]):
        msp.add_text(text).set_placement((0, 10 * i))
    msp.add_line((0, 0), (100, 0))
    doc.saveas(str(path))


def _texts(path: Path) -> list[str]:
    return [e.dxf.text for e in ezdxf.readfile(str(path)).modelspace().query("TEXT")]


def _failed_checks(manifest: dict) -> set[str]:
    return {c["id"] for c in manifest["validation"]["checks"] if not c["passed"]}


def test_clean_runs_pass_every_check():
    with tempfile.TemporaryDirectory() as tmp:
        everything = Path(tmp) / "everything.dxf"
        build_everything(everything)
        for src in [*CORPUS, everything]:
            engine = make_engine("EN" if "web" in src.parts else "ES")
            out = Path(tmp) / f"{src.stem}_DE.dxf"
            engine.translate_document(src, out)
            validation = engine.manifest["validation"]
            assert validation["status"] == "passed", (src.name, validation["violations"])
            assert [c["id"] for c in validation["checks"]] == list(CHECKS), src.name
            assert all(c["passed"] and c["critical"] for c in validation["checks"]), src.name
            assert validation["warnings"] == [], (src.name, validation["warnings"])
            assert engine.manifest["delivery"] == "delivered" and out.is_file(), src.name
            assert engine.manifest["output"]["sha256"], src.name
            assert not list(Path(tmp).glob("*.tmp")) and not list(Path(tmp).glob("*.rejected.*")), src.name
            assert engine.failed_count == 0, (src.name, engine.failed_count)
    print(f"  [PASS] {len(CORPUS) + 1} drawings: 5/5 checks pass, delivered, no label failed, no leftovers")


class _NumberChanger(DemoTranslator):
    """Changes a number, loses a protection tag or answers nothing, depending on the label."""

    def translate_text(self, text, target_lang="DE", **kwargs):
        if "250" in text:
            return DemoResult(f"[{target_lang}] " + text.replace("250", "260"))
        if "CAUDAL" in text:
            return DemoResult(f"[{target_lang}] " + text.replace('<x id="0"/>', '<x id="7"/>'))
        if "TAPA" in text:
            return DemoResult("   ")
        return super().translate_text(text, target_lang=target_lang, **kwargs)


def test_a_bad_answer_costs_one_label_not_the_drawing():
    with tempfile.TemporaryDirectory() as tmp:
        src, out = Path(tmp) / "i.dxf", Path(tmp) / "o.dxf"
        _drawing(src)
        engine = make_engine(translator=_NumberChanger())
        engine.translate_document(src, out)
        manifest = engine.manifest
        by_text = {l["original"]: l for l in manifest["labels"]}
        expected = {"PASO 250 ENTRE EJES": "protected_token_changed",
                    "CAUDAL 5 m3/h NOMINAL": "placeholder_not_restored",
                    "TAPA DE REGISTRO": "empty_translation"}
        for text, reason in expected.items():
            label = by_text[text]
            assert (label["state"], label["reason"]) == ("failed", reason), label
            assert label["final"] == text and label["changed"] is False, label
        assert "'250'" in by_text["PASO 250 ENTRE EJES"]["detail"], by_text["PASO 250 ENTRE EJES"]
        assert by_text["BOMBA DE AGUA"]["state"] == "translated"
        assert manifest["delivery"] == "delivered" and manifest["validation"]["status"] == "passed"
        assert manifest["coverage"] == "incomplete" and manifest["counts"]["failed"] == 3
        assert engine.failed_count == 3 and engine.translated_count == 1
        assert _texts(out) == ["PASO 250 ENTRE EJES", "[DE] BOMBA DE AGUA", "R5", "CAUDAL 5 m3/h NOMINAL",
                               "TAPA DE REGISTRO"], _texts(out)
    print("  [PASS] changed number / lost protection tag / empty answer: 3 labels failed and kept verbatim, "
          "drawing delivered, coverage incomplete")


class _Tamperer(DemoTranslator):
    """A translator that also reaches into the drawing: what the validator exists to catch."""

    def __init__(self, engine, tamper) -> None:
        self.engine, self.tamper, self.done = engine, tamper, False

    def translate_text(self, text, target_lang="DE", **kwargs):
        if not self.done:
            self.done = True
            self.tamper(self.engine)
        return super().translate_text(text, target_lang=target_lang, **kwargs)


def _touch_dimension(engine) -> None:
    slot = next(s for s in engine.inventory if s.read() == "R5")
    slot.entity.dxf.text = "R6"


def _move_line(engine) -> None:
    line = next(s for s in engine.inventory).entity.doc.modelspace().query("LINE").first
    line.dxf.end = (100, 5)


def _rejected(tamper, before_reading=False):
    tmp = tempfile.TemporaryDirectory()
    src, out = Path(tmp.name) / "i.dxf", Path(tmp.name) / "o.dxf"
    _drawing(src)
    engine = make_engine()
    if before_reading:
        # After the drawing's texts are captured, before the engine reads the labels one by one.
        neighbours = engine._labels_by_container
        engine._labels_by_container = lambda inventory: (tamper(engine), neighbours(inventory))[1]
    else:
        engine.translator = _Tamperer(engine, tamper)
    try:
        engine.translate_document(src, out)
    except DeliveryRejected as exc:
        return tmp, out, engine, exc
    raise AssertionError("the validator did not jump: the drawing was delivered")


def test_validator_jumps_when_a_dimension_is_touched_while_translating():
    tmp, out, _, exc = _rejected(_touch_dimension)
    with tmp:
        # The engine had already read the label, so its own record says "R5".
        label = next(l for l in exc.manifest["labels"] if l["original"] == "R5")
        assert exc.manifest["delivery"] == "rejected" and not out.exists() and label["final"] == "R5"
        hits = [v for v in exc.manifest["validation"]["violations"] if v.get("handle") == label["handle"]]
        assert {v["check"] for v in hits} == {"inventory_complete", "protected_tokens"}, hits
        assert any("the drawing has 'R6'" in v["detail"] for v in hits), hits


def test_validator_jumps_when_a_dimension_is_touched():
    tmp, out, engine, exc = _rejected(_touch_dimension, before_reading=True)
    with tmp:
        manifest = exc.manifest
        assert manifest is engine.manifest and manifest["delivery"] == "rejected"
        assert manifest["output"] is None and not out.exists(), "a rejected drawing got the requested name"
        assert Path(manifest["rejected_output"]).name == "o.rejected.dxf"
        assert Path(manifest["rejected_output"]).is_file()
        assert not out.with_name("o.dxf.tmp").exists()
        assert _failed_checks(manifest) == {"inventory_complete", "protected_tokens"}, _failed_checks(manifest)
        # The engine read the label after it was tampered with, so its own record says "R6";
        # the validator compares with what the drawing held before the engine started.
        handle = next(l["handle"] for l in manifest["labels"] if l["final"] == "R6")
        hits = [v for v in manifest["validation"]["violations"] if v.get("handle") == handle]
        assert {v["check"] for v in hits} == {"inventory_complete", "protected_tokens"}, hits
        assert any("'R5' -> 'R6'" in v["detail"] for v in hits), hits
        assert any("the drawing had 'R5'" in v["detail"] for v in hits), hits
        assert "not delivered" in str(exc) and handle in str(exc), str(exc)
    print(f"  [PASS] translator touches the dimension R5 -> R6: REJECTED, nothing under the requested name, "
          f"manifest names handle {handle}")


def test_validator_jumps_when_geometry_moves():
    tmp, out, engine, exc = _rejected(_move_line)
    with tmp:
        manifest = exc.manifest
        assert manifest["delivery"] == "rejected" and not out.exists()
        # seen twice: in memory, and in the saved file compared with the drawing saved unchanged
        assert _failed_checks(manifest) == {"geometry_by_handle", "saved_file_matches"}, _failed_checks(manifest)
        violations = manifest["validation"]["violations"]
        assert all(v["detail"].startswith("LINE:") for v in violations), violations
        assert len({v["handle"] for v in violations}) == 1 and violations[0]["handle"], violations
    print("  [PASS] translator moves a LINE end point: REJECTED by geometry_by_handle and by "
          "saved_file_matches, same handle named")


def test_validator_jumps_when_the_saved_file_differs():
    class BadSave(type(make_engine())):
        def _save_document(self, doc, path):
            doc.modelspace().query("TEXT").first.dxf.text = "ANOTHER TEXT"
            super()._save_document(doc, path)

    with tempfile.TemporaryDirectory() as tmp:
        src, out = Path(tmp) / "i.dxf", Path(tmp) / "o.dxf"
        _drawing(src)
        engine = BadSave({"deepl_api_key": "demo", "target_lang": "DE", "source_lang": "ES",
                          "use_glossaries": False, "disable_langdetect": True})
        engine.translator = DemoTranslator()
        try:
            engine.translate_document(src, out)
            raise AssertionError("the validator did not jump on a bad save")
        except DeliveryRejected as exc:
            assert _failed_checks(exc.manifest) == {"saved_file_matches"}, _failed_checks(exc.manifest)
            assert not out.exists()
    print("  [PASS] the file on disk differs from what was validated: REJECTED by saved_file_matches")


def test_validator_jumps_when_the_saved_file_has_other_geometry_or_tables():
    """The in-memory checks cannot see what changes while the file is written. The saved file is
    read tag by tag and compared, by handle, with the drawing saved unchanged."""
    def move_line(doc):
        doc.modelspace().query("LINE").first.dxf.end = (999, 999)

    def recolour_layer(doc):
        doc.layers.get("0").dxf.color = 3            # not an entity: an entry of the LAYER table

    def drop_a_text(doc):
        doc.modelspace().delete_entity(doc.modelspace().query("LINE").first)

    for change, expected in ((move_line, "LINE: the saved file differs"), (recolour_layer, "LAYER: the saved file differs"),
                             (drop_a_text, "LINE missing in the saved file")):
        class BadSave(type(make_engine())):
            def _save_document(self, doc, path, change=change):
                change(doc)
                super()._save_document(doc, path)

        with tempfile.TemporaryDirectory() as tmp:
            src, out = Path(tmp) / "i.dxf", Path(tmp) / "o.dxf"
            _drawing(src)
            engine = BadSave({"deepl_api_key": "demo", "target_lang": "DE", "source_lang": "ES",
                              "use_glossaries": False, "disable_langdetect": True})
            engine.translator = DemoTranslator()
            try:
                engine.translate_document(src, out)
                raise AssertionError(f"the validator did not jump: {change.__name__}")
            except DeliveryRejected as exc:
                assert _failed_checks(exc.manifest) == {"saved_file_matches"}, (change.__name__, _failed_checks(exc.manifest))
                details = [v["detail"] for v in exc.manifest["validation"]["violations"]]
                assert any(expected in detail for detail in details), (change.__name__, details)
                assert not out.exists() and not list(Path(tmp).glob("*.tmp")), list(Path(tmp).iterdir())
    print("  [PASS] changed while saving (a LINE moved, a LAYER recoloured, an entity dropped): "
          "REJECTED by saved_file_matches, no temporary file left")


def _r12_drawing(path: Path, with_handles: bool) -> None:
    """TEXT and LINE as DXF R12: written by ezdxf with handles, or exported without any."""
    if with_handles:
        doc = ezdxf.new("R12", setup=True)
    else:
        doc = ezdxf.new("R2018", setup=True)
    doc.modelspace().add_text("BOMBA DE AGUA")
    doc.modelspace().add_line((0, 0), (100, 0))
    if with_handles:
        doc.saveas(str(path))
    else:
        from ezdxf.addons import r12export
        r12export.saveas(doc, str(path))


def test_r12_drawings_are_delivered_and_really_compared():
    """DXF R12. (1) ezdxf stamps an R12 file in the XDATA of the model space block, not in a
    DICTIONARYVAR: the saved-file check saw the time change and rejected every R12 drawing.
    (2) An R12 file may have no handles at all: the check then had one to three objects to
    compare and passed whatever the file held. Objects without a handle are compared by position."""
    from cadlingua.dxf_raw import raw_fingerprints

    for with_handles in (True, False):
        with tempfile.TemporaryDirectory() as tmp:
            src, out = Path(tmp) / "i.dxf", Path(tmp) / "o.dxf"
            _r12_drawing(src, with_handles)
            assert ezdxf.readfile(str(src)).dxfversion == "AC1009"
            engine = make_engine()
            engine.translate_document(src, out)                  # (1) used to raise DeliveryRejected
            assert engine.manifest["validation"]["status"] == "passed", engine.manifest["validation"]
            assert out.is_file() and engine.manifest["counts"]["translated"] == 1
            # (2) the entities are in the comparison, by handle or, in a file without handles, by position
            for name, compared in (("input", raw_fingerprints(src)), ("output", raw_fingerprints(out))):
                kinds = [kind for kind, _digest, _extra in compared.values()]
                assert "TEXT" in kinds and "LINE" in kinds, (name, sorted(set(kinds)))
            by_position = [key.startswith("@") for key, value in raw_fingerprints(src).items()
                           if value[0] in ("TEXT", "LINE")]
            assert by_position == [not with_handles] * 2, (with_handles, by_position)

        # a save that moves the LINE is caught in both kinds of R12 file
        class BadSave(type(make_engine())):
            def _save_document(self, doc, path):
                doc.modelspace().query("LINE").first.dxf.end = (999, 999)
                super()._save_document(doc, path)

        with tempfile.TemporaryDirectory() as tmp:
            src, out = Path(tmp) / "i.dxf", Path(tmp) / "o.dxf"
            _r12_drawing(src, with_handles)
            engine = BadSave({"deepl_api_key": "demo", "target_lang": "DE", "source_lang": "ES",
                              "use_glossaries": False, "disable_langdetect": True})
            engine.translator = DemoTranslator()
            try:
                engine.translate_document(src, out)
                raise AssertionError(f"R12 (handles: {with_handles}): a moved LINE was delivered")
            except DeliveryRejected as exc:
                assert _failed_checks(exc.manifest) == {"saved_file_matches"}, _failed_checks(exc.manifest)
                assert any("LINE" in v["detail"] for v in exc.manifest["validation"]["violations"])
    print("  [PASS] DXF R12 with and without handles: a correct translation is delivered, and a LINE "
          "moved while saving is rejected (objects without a handle are compared by position)")


def test_every_corpus_drawing_exported_as_r12_is_delivered():
    """An R12 file without handles gets new ones when it is read back, so labels paired by handle
    looked "missing in the saved file": 9 of the 17 corpus drawings were rejected as R12. With the
    same holders in the same order they are paired by position, and a changed text is still caught."""
    from ezdxf.addons import r12export

    with tempfile.TemporaryDirectory() as tmp:
        delivered = 0
        for index, source in enumerate(CORPUS):
            src, out = Path(tmp) / f"r12_{index}.dxf", Path(tmp) / f"r12_{index}_DE.dxf"
            r12export.saveas(ezdxf.readfile(str(source)), str(src))
            engine = make_engine("EN" if "web" in source.parts else "ES")
            engine.translate_document(src, out)
            assert engine.manifest["validation"]["status"] == "passed", (source.name, engine.manifest["validation"])
            delivered += out.is_file()
        assert delivered == len(CORPUS) == 17, (delivered, len(CORPUS))

        # the control: a save that writes another text into such a file is rejected
        class BadSave(type(make_engine())):
            def _save_document(self, doc, path):
                doc.modelspace().query("INSERT").first.attribs[0].dxf.text = "ANOTHER TEXT"
                super()._save_document(doc, path)

        attrib = next(p for p in CORPUS if p.name == "attrib-2018.dxf")
        src, out = Path(tmp) / "attrib_r12.dxf", Path(tmp) / "attrib_r12_DE.dxf"
        r12export.saveas(ezdxf.readfile(str(attrib)), str(src))
        engine = BadSave({"deepl_api_key": "demo", "target_lang": "DE", "source_lang": "EN",
                          "use_glossaries": False, "disable_langdetect": True})
        engine.translator = DemoTranslator()
        try:
            engine.translate_document(src, out)
            raise AssertionError("a text changed while saving an R12 file without handles was delivered")
        except DeliveryRejected as exc:
            assert "saved_file_matches" in _failed_checks(exc.manifest), _failed_checks(exc.manifest)
            assert any("ANOTHER TEXT" in v["detail"] for v in exc.manifest["validation"]["violations"])
    print(f"  [PASS] the {len(CORPUS)} corpus drawings exported as R12 (no handles): all delivered; "
          "a text changed while saving one of them is rejected")


def _record(slot, original, final, state="translated", action="translated", **extra) -> LabelRecord:
    return LabelRecord(handle=slot.handle, container=slot.container, container_kind=slot.container_kind,
                       entity_type=slot.entity_type, field=slot.field, state=state, reason=state,
                       original=original, final=final, action=action, **extra)


def _by_hand(mutate, records_for=None):
    """validate() on a document changed by hand; returns {check id: number of violations}."""
    doc = ezdxf.new("R2018", setup=True)
    msp = doc.modelspace()
    msp.add_text("BOMBA DE AGUA")
    msp.add_mtext("VALVULA DE CIERRE", dxfattribs={"char_height": 2.5, "width": 40})
    before = Inventory(doc, signatures=True)
    before_texts = before.texts()
    records = [_record(s, s.read(), s.read(), "preserved", "kept") for s in before]
    mutate(doc, records)
    if records_for:
        records = records_for(Inventory(doc), before_texts)
    after = Inventory(doc, signatures=True)
    result = validate(before, before_texts, after, after.texts(), records)
    return {c["id"]: c["violations"] for c in result["checks"] if c["violations"]}


def test_each_check_catches_its_own_violation():
    def shrink(declared):
        def mutate(doc, records):
            mtext = doc.modelspace().query("MTEXT").first
            mtext.dxf.char_height = 2.0
            if declared:
                records[1].adjustments = {"char_height": [2.5, 2.0]}
        return mutate

    def too_small(doc, records):
        doc.modelspace().query("MTEXT").first.dxf.char_height = 1.0
        records[1].adjustments = {"char_height": [2.5, 1.0]}

    def leftover(doc, records):
        doc.modelspace().query("TEXT").first.dxf.text = '[DE] BOMBA <x id="0"/> DE AGUA'
        records[0].final, records[0].state, records[0].action = '[DE] BOMBA <x id="0"/> DE AGUA', "translated", "translated"

    assert _by_hand(lambda doc, records: None) == {}
    assert _by_hand(shrink(declared=False)) == {"geometry_by_handle": 1}
    assert _by_hand(shrink(declared=True)) == {}
    assert _by_hand(too_small) == {"geometry_by_handle": 1}
    assert _by_hand(lambda doc, records: doc.modelspace().add_line((0, 0), (1, 1))) == {"geometry_by_handle": 1}
    assert _by_hand(lambda doc, records: records.pop()) == {"inventory_complete": 1}
    assert _by_hand(lambda doc, records: doc.modelspace().add_text("ETIQUETA NUEVA")) == {
        "inventory_complete": 1, "geometry_by_handle": 1}
    assert _by_hand(lambda doc, records: setattr(records[0], "state", "")) == {"inventory_complete": 1}
    # (the leftover tag carries a digit, so the token check sees it too)
    assert _by_hand(leftover) == {"protected_tokens": 1, "placeholders_restored": 1}
    print("  [PASS] validate() by hand: undeclared / excessive MTEXT shrink, added entity, missing record, "
          "new label, record without state, leftover tag: each caught by its check; declared shrink passes")


def test_protected_tokens():
    assert protected_tokens("AJUSTE H7/h6 mm") == Counter({("number", "7"): 1, ("number", "6"): 1,
                                                          ("code", "H7/h6"): 1})
    assert protected_tokens("[DE] LONGITUD <> 250 mm") == Counter({
        ("number", "250"): 1, ("unit", "250mm"): 1, ("measure", "<>"): 1})
    assert protected_tokens("DEMO-001-A, Ø12 (1:50)") == Counter({
        ("number", "001"): 1, ("number", "12"): 1, ("number", "1"): 1, ("number", "50"): 1,
        ("code", "DEMO-001-A"): 1, ("code", "Ø12"): 1, ("code", "1:50"): 1})
    assert protected_tokens("TOL +0.1/-0.1") == Counter({("number", "0.1"): 2, ("code", "+0.1/-0.1"): 1})
    assert protected_tokens("3605,55") == Counter({("number", "3605,55"): 1})
    assert protected_tokens("BOMBA DE AGUA") == Counter()
    # the demo marker and a translation that moves words do not disturb the multiset
    assert protected_tokens("2 TALADROS M8") == protected_tokens("[DE] M8 BOHRUNGEN, 2")
    assert protected_tokens("PASO 250") != protected_tokens("SCHRITT 260")
    assert protected_tokens("1,5") != protected_tokens("1.5")
    print("  [PASS] protected tokens: numbers, codes, units, tolerances and <> as a multiset")


def test_short_units_next_to_a_number_are_protected():
    """`LENGTH 5 in` -> `LÄNGE 5 en` was accepted: only the units the engine shields were compared."""
    from cadlingua.postconditions import label_problem

    def problem(before, after):
        return label_problem(before, after, before, after)

    changed = [("LENGTH 5 in", "LÄNGE 5 en"), ("PAR 40 Nm", "DREHMOMENT 40 nm"), ("FUERZA 3 kN", "KRAFT 3 KN"),
               ("TENSION 24 V", "SPANNUNG 24 W"), ("CAPACIDAD 5 l", "INHALT 5 L"), ("GIRO 90°", "DREHUNG 90")]
    for before, after in changed:
        found = problem(before, after)
        assert found and found[0] == "protected_token_changed", (before, after, found)
    assert "unit '5in'" in problem("LENGTH 5 in", "LÄNGE 5 en")[1]

    kept = [("LENGTH 5 in", "LÄNGE 5 in"), ("TENSION 24 V MAX", "MAX. SPANNUNG 24 V"),
            ("HOJA 1 DE 2", "BLATT 1 VON 2"),            # a word after a number is not a unit
            ("DE 3 A 5 MM", "VON 3 BIS 5 MM"),           # "A" between two numbers is "to"
            ("2 tornillos y 3 tuercas", "2 Schrauben und 3 Muttern"),
            ("PRESION 10 bar", "DRUCK 10 bar")]
    for before, after in kept:
        assert problem(before, after) is None, (before, after, problem(before, after))
    assert protected_tokens("PRESION 10 bar")[("unit", "10bar")] == 1          # counted once, not twice
    print("  [PASS] 5 in -> 5 en, 40 Nm -> 40 nm, 3 kN -> 3 KN, 24 V -> 24 W, 5 l -> 5 L, 90° -> 90: "
          "protected_token_changed; '1 DE 2' -> '1 VON 2' and '3 A 5' -> '3 BIS 5' are free to change")


class _Polish(DemoTranslator):
    """Answers with characters that a DXF older than R2007 (code page 1252) cannot hold."""

    TEXT = "Zbiornik dźwigni łącznik"

    def translate_text(self, text, target_lang="PL", **kwargs):
        return DemoResult(self.TEXT)


def test_characters_outside_the_code_page_are_not_a_mismatch():
    """In a DXF older than R2007 ezdxf writes such a character as backslash-U+XXXX and reads it
    back that way. The saved-file check compared it literally and rejected a correct drawing."""
    for version in ("R12", "R2000", "R2004", "R2007", "R2018"):
        with tempfile.TemporaryDirectory() as tmp:
            src, out = Path(tmp) / "i.dxf", Path(tmp) / "o.dxf"
            doc = ezdxf.new(version, setup=True)
            doc.modelspace().add_text("DEPOSITO DE PALANCA")
            doc.saveas(str(src))
            engine = make_engine(translator=_Polish())
            engine.translate_document(src, out)             # used to raise DeliveryRejected on R2000/R2004
            assert engine.manifest["validation"]["status"] == "passed", (version, engine.manifest["validation"])
            assert engine.manifest["labels"][0]["final"] == _Polish.TEXT
            raw = out.read_bytes()
            saved = ezdxf.readfile(str(out)).modelspace().query("TEXT").first.dxf.text
            if version in ("R12", "R2000", "R2004"):
                assert b"U+017A" in raw.upper() and "U+" in saved, version     # written as code points
            else:
                assert saved == _Polish.TEXT, (version, saved)
            assert _decode_code_points(saved) == _Polish.TEXT, (version, saved)
    print("  [PASS] Polish answer on R12, R2000, R2004, R2007 and R2018: delivered; on the old versions the file "
          "holds the characters as code points and the check reads them as the same text")


def test_entities_that_cannot_be_fingerprinted_are_not_a_plain_pass():
    """If the data of some entities cannot be read for the comparison, the checks did not see
    everything: the status is `passed_unverified`, with the number, never `passed`."""
    from cadlingua import inventory, runtime
    real_tags = inventory._tags

    def no_tags_for_lines(entity):
        return None if entity.dxftype() == "LINE" else real_tags(entity)

    inventory._tags = no_tags_for_lines
    try:
        with tempfile.TemporaryDirectory() as tmp:
            src, out = Path(tmp) / "i.dxf", Path(tmp) / "o.dxf"
            _drawing(src)                                    # five TEXT and one LINE
            engine = make_engine()
            engine.translate_document(src, out)
            validation = engine.manifest["validation"]
            assert validation["status"] == "passed_unverified", validation["status"]
            assert validation["unverified_entities"] == 1 and validation["violations_total"] == 0, validation
            assert "could not be fingerprinted" in validation["warnings"][0]
            assert engine.manifest["delivery"] == "delivered" and out.is_file()
            summary = runtime.translate_file(src, Path(tmp) / "o2.dxf", {
                "deepl_api_key": "demo", "target_lang": "DE", "source_lang": "ES", "use_glossaries": False,
                "disable_langdetect": True, "demo": True})
            assert (summary["validation"], summary["unverified_entities"]) == ("passed_unverified", 1), summary
    finally:
        inventory._tags = real_tags
    print("  [PASS] one entity that cannot be fingerprinted: validation passed_unverified (1), delivered, "
          "said in the manifest and the summary")


if __name__ == "__main__":
    import traceback
    tests = [test_clean_runs_pass_every_check, test_a_bad_answer_costs_one_label_not_the_drawing,
             test_entities_that_cannot_be_fingerprinted_are_not_a_plain_pass,
             test_characters_outside_the_code_page_are_not_a_mismatch,
             test_validator_jumps_when_a_dimension_is_touched_while_translating,
             test_validator_jumps_when_a_dimension_is_touched, test_validator_jumps_when_geometry_moves,
             test_validator_jumps_when_the_saved_file_differs,
             test_validator_jumps_when_the_saved_file_has_other_geometry_or_tables,
             test_r12_drawings_are_delivered_and_really_compared,
             test_every_corpus_drawing_exported_as_r12_is_delivered,
             test_each_check_catches_its_own_violation,
             test_protected_tokens, test_short_units_next_to_a_number_are_protected]
    failed = 0
    for fn in tests:
        try:
            fn()
        except Exception as e:
            failed += 1
            print(f"  [FAIL] {fn.__name__}: {e}")
            traceback.print_exc(limit=3)
    print(f"\npostconditions: {len(tests) - failed}/{len(tests)} passed.")
    sys.exit(1 if failed else 0)
