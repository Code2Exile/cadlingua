"""cadlingua-review: approving labels and exporting them as TMX. No key, no network."""
from __future__ import annotations

import json
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cadlingua import demo, review, runtime  # noqa: E402

LANG = "{http://www.w3.org/XML/1998/namespace}lang"
PIECE = Path(__file__).resolve().parents[2] / "public_corpus" / "demo_piece_es.dxf"


def _label(handle, original, final, state="translated", kind="TEXT", field="text", **extra):
    return {"handle": handle, "entity_type": kind, "field": field, "state": state, "original": original,
            "final": final, "changed": original != final, **extra}


def _write(path, *labels, **over):
    labels = labels or (
        _label("8A", "CHAPA DE ACERO", "STAHLBLECH"),
        _label("8B", "R5", "R5", state="preserved"),
        _label("8C", r"{\fArial|b1;EJE & <TAPA>\P10 mm}", r"{\fArial|b1;WELLE & <DECKEL>\P10 mm}", kind="MTEXT"),
        _label("8D", "PELIGRO", "GEFAHR", safety=True),
        _label("8E", "TUBO", "ROHR", state="needs_review"),
        _label("8F", "EJE", "EJE", state="needs_review"))
    path.write_text(json.dumps({"schema": "cadlingua.manifest/1", "demo": False, "delivery": "delivered",
                                "target_lang": "DE", "labels": list(labels), **over}), encoding="utf-8")
    return str(path)


def _approved(path):
    return {label["handle"]: label["approved"]["text"]
            for label in json.loads(Path(path).read_text(encoding="utf-8"))["labels"] if "approved" in label}


def _pairs(tmx):
    root = ET.parse(tmx).getroot()
    assert root.tag == "tmx" and root.get("version") == "1.4"
    return [{tuv.get(LANG): tuv.find("seg").text for tuv in unit.iter("tuv")} for unit in root.iter("tu")]


def test_all_leaves_what_a_person_has_to_look_at(tmp_path, capsys):
    path = _write(tmp_path / "m.json")
    assert review.main(["approve", path, "--all", "--by", "IF"]) == 0
    assert set(_approved(path)) == {"8A", "8C"}
    out = capsys.readouterr().out
    assert "2 approved" in out and "8D:text, 8E:text, 8F:text" in out
    assert review.main(["approve", path, "--label", "8d", "--label", "8E"]) == 0
    assert review.main(["approve", path, "--label", "8A", "--undo"]) == 0
    assert set(_approved(path)) == {"8C", "8D", "8E"}


def test_tmx_holds_only_the_approved_labels_as_they_are_read(tmp_path):
    path, out = _write(tmp_path / "m.json"), tmp_path / "memory.tmx"
    review.main(["approve", path, "--all", "--by", "IF"])
    assert review.main(["tmx", path, "--source", "es", "-o", str(out)]) == 0
    assert _pairs(out) == [{"ES": "CHAPA DE ACERO", "DE": "STAHLBLECH"},
                           {"ES": "EJE & <TAPA>\n10 mm", "DE": "WELLE & <DECKEL>\n10 mm"}]
    unit = next(ET.parse(out).getroot().iter("tu"))
    assert unit.get("creationid") == "IF" and len(unit.get("creationdate")) == len("20261227T100000Z")


def test_a_correction_goes_to_the_memory_and_not_to_the_label(tmp_path):
    path = _write(tmp_path / "m.json")
    assert review.main(["approve", path, "--label", "8F", "--text", "WELLE"]) == 0
    assert _approved(path) == {"8F": "WELLE"}
    label = json.loads(Path(path).read_text(encoding="utf-8"))["labels"][5]
    assert (label["final"], label["state"]) == ("EJE", "needs_review")


@pytest.mark.parametrize("arguments, message", [
    (["--label", "8B"], "its state is preserved"),
    (["--label", "8F"], "give its translation with --text"),
    (["--label", "FF"], "no such label"),
    (["--label", "8C", "--text", "WELLE 12 mm"], "8C:text"),            # 10 mm became 12 mm
    (["--label", "8A", "--text", " "], "no text"),
    (["--label", "8A", "--label", "8B"], "its state is preserved"),     # all or none
])
def test_what_cannot_be_approved_changes_nothing(tmp_path, capsys, arguments, message):
    path = _write(tmp_path / "m.json")
    assert review.main(["approve", path, *arguments]) == 1
    assert message in capsys.readouterr().err and _approved(path) == {}


def test_an_entity_with_two_labels_needs_the_field(tmp_path, capsys):
    path = _write(tmp_path / "m.json", _label("9", "EJE", "WELLE", kind="MULTILEADER", field="block_attrib[0]"),
                  _label("9", "TUBO", "ROHR", kind="MULTILEADER", field="block_attrib[1]"))
    assert review.main(["approve", path, "--label", "9"]) == 1
    assert "block_attrib[0], 9:block_attrib[1]" in capsys.readouterr().err
    assert review.main(["approve", path, "--label", "9:block_attrib[1]"]) == 0


@pytest.mark.parametrize("over, message", [
    ({"demo": True}, "demo mode"), ({"delivery": "rejected"}, "not delivered"), ({"schema": "other"}, "not a CADlingua"),
])
def test_manifests_that_are_refused(tmp_path, capsys, over, message):
    assert review.main(["approve", _write(tmp_path / "m.json", **over), "--all"]) == 1
    assert message in capsys.readouterr().err


def test_export_over_several_drawings(tmp_path, capsys):
    out = tmp_path / "memory.tmx"
    a = _write(tmp_path / "a.json", _label("1", "TAPA", "DECKEL"))
    b = _write(tmp_path / "b.json", _label("7", "TAPA", "DECKEL"), _label("8", "TUBO", "ROHR"))
    c = _write(tmp_path / "c.json", _label("2", "TAPA", "HAUBE"))
    d = _write(tmp_path / "d.json", _label("2", "TAPA", "COVER"), target_lang="EN-GB")
    export = lambda *paths, to=out: review.main(["tmx", *paths, "--source", "ES", "-o", str(to)])  # noqa: E731
    assert export(a) == 1 and "no approved labels" in capsys.readouterr().err
    for path in (a, b, c, d):
        review.main(["approve", path, "--all"])
    capsys.readouterr()
    assert export(a, c) == 1
    err = capsys.readouterr().err
    assert "'DECKEL' (a.json 1:text) / 'HAUBE' (c.json 2:text)" in err
    assert export(a, d) == 1 and "DE, EN-GB" in capsys.readouterr().err
    assert export(a, b, to=tmp_path / "drawing.dxf") == 1
    assert not out.exists() and not (tmp_path / "drawing.dxf").exists()
    assert export(a, b) == 0 and len(_pairs(out)) == 2, "the same pair twice is one unit"


def test_a_new_run_keeps_the_approvals_of_the_one_before(tmp_path, monkeypatch):
    """Translating again writes a new manifest over the old one: the review must survive it."""
    class Translator(demo.DemoTranslator):
        def translate_text(self, text, **kwargs):
            return demo.DemoResult(text.replace("CHAPA DE ACERO", "STAHLBLECH"))

    monkeypatch.setattr(demo, "DemoTranslator", Translator)
    config = {"deepl_api_key": "x", "source_lang": "ES", "target_lang": "DE", "use_glossaries": False, "demo": True}
    out = tmp_path / "p_DE.dxf"
    first = Path(runtime.translate_file(PIECE, out, config)["manifest"])
    manifest = json.loads(first.read_text(encoding="utf-8"))
    manifest["demo"] = False                    # the stand-in above plays the part of DeepL
    first.write_text(json.dumps(manifest), encoding="utf-8")
    assert review.main(["approve", str(first), "--all"]) == 0
    assert _approved(first) == {"8A": "STAHLBLECH"}

    again = runtime.translate_file(PIECE, out, config)
    kept = tmp_path / "p_DE.dxf.approved-1.manifest.json"
    assert again["approved_manifest"] == str(kept) and _approved(kept) == {"8A": "STAHLBLECH"}
    assert _approved(first) == {}
    assert "approved_manifest" not in runtime.translate_file(PIECE, out, config), "nothing approved, nothing to keep"


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))
