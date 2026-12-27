"""cadlingua-log: everything read from a drawing, the faults it shows, and two runs compared."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import ezdxf
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cadlingua import extraction_log as log  # noqa: E402
from cadlingua import runtime  # noqa: E402

CORPUS = Path(__file__).resolve().parents[2] / "public_corpus"


def _drawing(path):
    doc = ezdxf.new("R2018", setup=True, units=4)
    msp = doc.modelspace()
    msp.add_text("4x %%c12 H7", dxfattribs={"layer": "NOTAS", "height": 3.5, "style": "OpenSans", "color": 1}).set_placement(
        (10, 20), align=ezdxf.enums.TextEntityAlignment.MIDDLE_CENTER)
    msp.add_mtext(r"{\C1;\H2x;TAPA}\PDE ACERO", dxfattribs={"insert": (5, 6), "char_height": 2, "width": 40})
    msp.add_text("%%UTITULO")
    msp.add_text("SECCIÃ“N")
    msp.add_linear_dim(base=(0, 10), p1=(0, 0), p2=(50, 0), text="60").render()
    doc.saveas(path)
    return path


def _rows(*labels, **head):
    return [{"type": "drawing", "schema": log.SCHEMA, "drawing": "d", "file": "p.dxf", **head},
            *({"type": "label", "drawing": "d", "field": "text", "entity": "TEXT", **label} for label in labels)]


def test_a_label_says_what_where_and_how(tmp_path):
    rows = log.read_drawing(_drawing(tmp_path / "p.dxf"))
    size, mtext = [row for row in rows if row["type"] == "label"][:2]
    assert (size["raw"], size["text"], size["layer"], size["container"]) == (
        "4x %%c12 H7", "4x Ø12 H7", "NOTAS", "layout:Model")
    assert size["at"] == [10.0, 20.0], "aligned text is where its alignment point is"
    assert size["format"] == {"style": "OpenSans", "font": "OpenSans-Regular.ttf", "height": 3.5, "color": 1}
    assert size["sizes"] == [{"kind": "diameter", "value": 12.0, "count": 4, "fit": "H7"}]
    assert (mtext["text"], mtext["at"], mtext["format"]["codes"]) == ("TAPA\nDE ACERO", [5.0, 6.0], "CHP")


def test_every_public_drawing_can_be_logged():
    drawings = sorted(CORPUS.rglob("*.dxf"))
    assert drawings
    for path in drawings:
        head, *rows = log.read_drawing(path)
        assert head["labels"] + head["dimensions"] == len(rows), path.name
        assert all(row["at"] for row in rows), path.name


def test_write_with_the_manifest_and_analyze(tmp_path, capsys):
    drawing, out = _drawing(tmp_path / "p.dxf"), tmp_path / "log.jsonl"
    config = {"deepl_api_key": "x", "source_lang": "ES", "target_lang": "DE", "use_glossaries": False, "demo": True}
    manifest = runtime.translate_file(drawing, tmp_path / "p_DE.dxf", config)["manifest"]
    assert log.main(["write", str(drawing), "--manifest", manifest, "-o", str(out)]) == 0
    rows = log.read_log(out)
    assert rows[0]["target_lang"] == "DE" and rows[0]["demo"] is True
    tapa = next(row for row in rows if row.get("text", "").startswith("TAPA"))
    assert tapa["state"] in ("translated", "needs_review") and "[DE] TAPA" in tapa["final"]
    capsys.readouterr()

    assert log.main(["analyze", str(out)]) == 0
    printed = capsys.readouterr().out
    assert "'60', measures 50.0" in printed and "'%%UTITULO'" in printed and "'SECCIÃ“N'" in printed
    assert "may not fit" not in printed, "the demo mark is not a translation"
    assert log.main(["analyze", str(out), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["drawings"] == 1
    # The manifest of another drawing is a mistake, not a log without outcomes.
    assert log.main(["write", str(CORPUS / "demo_piece_es.dxf"), "--manifest", manifest, "-o", str(tmp_path / "x.jsonl")]) == 1
    assert "none of these drawings" in capsys.readouterr().err and not (tmp_path / "x.jsonl").exists()


def test_faults_of_the_translations():
    problems = log.analyze(_rows(
        {"handle": "1", "text": "TAPA", "final": "DECKEL", "state": "translated"},
        {"handle": "2", "text": "TAPA", "final": "HAUBE", "state": "translated"},
        {"handle": "3", "text": "EJE DE ACERO", "final": "WELLE AUS EDELSTAHL GEFERTIGT", "state": "translated"},
        {"handle": "4", "text": "", "note": "proxy_entity", "state": "unsupported", "reason": "proxy_entity"},
        target_lang="DE"))["problems"]
    assert problems["translated: same text, different translations"] == ["'TAPA': 'DECKEL' (p.dxf 1) / 'HAUBE' (p.dxf 2)"]
    assert problems["translated: over 30 % longer, may not fit"] == ["p.dxf 3: 'EJE DE ACERO' -> 'WELLE AUS EDELSTAHL GEFERTIGT'"]
    assert problems["label: text not read"] == ["p.dxf 4 (proxy_entity)"] and "unsupported: proxy_entity" in problems


def test_two_runs_compared(tmp_path, capsys):
    old, new = tmp_path / "old.jsonl", tmp_path / "new.jsonl"
    log.write_log(old, _rows({"handle": "1", "text": "TAPA", "state": "needs_review"}, {"handle": "2", "text": "EJE"},
                             {"handle": "9", "text": "IGUAL"}))
    log.write_log(new, _rows({"handle": "1", "text": "TAPA", "state": "translated"}, {"handle": "3", "text": "TUBO"},
                             {"handle": "9", "text": "IGUAL"}))
    assert log.main(["analyze", str(new), "--before", str(old)]) == 0
    printed = capsys.readouterr().out
    assert "3 changes" in printed and "state 'needs_review' -> 'translated'" in printed
    assert "2 (label): no longer read, it was 'EJE'" in printed and "3 (label): read now, 'TUBO'" in printed
    other = tmp_path / "other.jsonl"
    log.write_log(other, [{**row, "drawing": "e"} for row in _rows({"handle": "1", "text": "TAPA"})])
    assert log.main(["analyze", str(new), "--before", str(other)]) == 1
    assert "no drawing in common" in capsys.readouterr().err


def test_what_is_refused(tmp_path):
    drawing = _drawing(tmp_path / "p.dxf")
    with pytest.raises(SystemExit):
        log.main(["write", str(drawing), "-o", str(drawing)])
    assert log.main(["write", str(tmp_path / "none.dxf"), "-o", str(tmp_path / "l.jsonl")]) == 1
    assert log.main(["analyze", str(drawing)]) == 1
    assert log.main(["write", str(drawing), "--manifest", str(drawing), "-o", str(tmp_path / "l.jsonl")]) == 1


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))
