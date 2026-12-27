"""The review as an Excel sheet: write it, mark and correct it as a person would, read it back."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from openpyxl import load_workbook

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from cadlingua import review  # noqa: E402
from test_review import _approved, _label, _write  # noqa: E402


@pytest.fixture
def files(tmp_path):
    path = _write(tmp_path / "plan_DE.dxf.manifest.json",
                  _label("8A", "CHAPA DE ACERO", "STAHLBLECH", reason="translated"),
                  _label("8B", "R5", "R5", state="preserved", reason="technical_value"),
                  _label("8C", r"{\fArial|b1;EJE\P10 mm}", r"{\fArial|b1;WELLE\P10 mm}", kind="MTEXT", reason="translated"),
                  _label("8D", "PELIGRO", "GEFAHR", state="needs_review", reason="safety_text", safety=True),
                  _label("8F", "EJE", "EJE", state="needs_review", reason="short_uppercase_word"),
                  _label("8E1", "CHAPA DE ACERO", "STAHLBLECH", reason="translated"),
                  _label("90", "=SUMA DE CARGAS", "=SUMME DER LASTEN", reason="translated"))
    assert review.main(["sheet", path]) == 0
    return path, tmp_path / "plan_DE.dxf.review.xlsx"


def _fill(sheet, **rows):
    """_fill(sheet, EJE=("yes", "WELLE")): write the decision and, if given, the translation of a row."""
    book = load_workbook(sheet)
    for row in book.active.iter_rows(min_row=2):
        for decision_and_text in [rows[key] for key in rows if key.replace("_", " ") == row[1].value]:
            row[0].value = decision_and_text[0]
            if len(decision_and_text) > 1:
                row[2].value = decision_and_text[1]
    book.properties.keywords = "rewritten"        # LibreOffice does this when it saves
    book.save(sheet)


def test_one_row_per_text_and_what_needs_a_look_first(files):
    _, sheet = files
    page = load_workbook(sheet).active
    rows = [[cell.value for cell in row] for row in page.iter_rows(min_row=2)]
    assert [(row[1], row[2], row[4]) for row in rows] == [
        ("PELIGRO", "GEFAHR", 1), ("EJE", None, 1), ("CHAPA DE ACERO", "STAHLBLECH", 2),
        ("EJE\n10 mm", "WELLE\n10 mm", 1), ("=SUMA DE CARGAS", "=SUMME DER LASTEN", 1)]
    assert rows[0][3] == "safety text" and "may be a code" in rows[1][3] and not rows[2][3]
    assert page["B6"].data_type == "s", "a text that starts with = is not a formula"
    assert page.column_dimensions["G"].hidden


def test_marked_rows_are_approved_with_their_corrections(files, capsys):
    path, sheet = files
    _fill(sheet, CHAPA_DE_ACERO=("yes", "Stahlblech"), EJE=("Sí", "WELLE"), PELIGRO=("x",))
    assert review.main(["approve", path, "--sheet", str(sheet), "--by", "IF"]) == 0
    assert _approved(path) == {"8A": "Stahlblech", "8E1": "Stahlblech", "8F": "WELLE", "8D": "GEFAHR"}
    assert json.loads(Path(path).read_text(encoding="utf-8"))["labels"][0]["approved"]["by"] == "IF"
    assert "WARNING" not in capsys.readouterr().err


def test_a_correction_without_yes_is_said_and_not_approved(files, capsys):
    path, sheet = files
    _fill(sheet, CHAPA_DE_ACERO=(None, "Blech"), PELIGRO=("yes",))
    assert review.main(["approve", path, "--sheet", str(sheet)]) == 0
    assert _approved(path) == {"8D": "GEFAHR"} and "not approved: row 4" in capsys.readouterr().err


@pytest.mark.parametrize("rows, message", [
    ({"EJE": ("yes",)}, "row 3: marked `yes` without a translation"),
    ({"EJE": ("maybe", "WELLE")}, "row 3: 'maybe' is not an answer"),
    ({"EJE\n10_mm": ("yes", "WELLE 12 mm")}, "8C:text"),            # 10 mm became 12 mm
])
def test_a_mistake_in_a_row_approves_nothing(files, capsys, rows, message):
    path, sheet = files
    _fill(sheet, PELIGRO=("yes",), **rows)
    assert review.main(["approve", path, "--sheet", str(sheet)]) == 1
    assert message in capsys.readouterr().err and _approved(path) == {}


def test_other_files_are_refused_and_a_review_is_not_overwritten(files, tmp_path, capsys):
    path, sheet = files
    assert review.main(["sheet", path]) == 1 and "may hold your review" in capsys.readouterr().err
    other = _write(tmp_path / "other.json", _label("8D", "TUBO", "ROHR", reason="translated"))
    assert review.main(["approve", other, "--sheet", str(sheet)]) == 1
    assert "another drawing" in capsys.readouterr().err
    assert review.main(["approve", path, "--sheet", path]) == 1 and "cannot be read" in capsys.readouterr().err
    assert _approved(path) == {}


def test_the_sheet_alone_gives_the_approvals(files):
    path, sheet = files
    _fill(sheet, CHAPA_DE_ACERO=("yes", "Blech"), PELIGRO=("no", "ACHTUNG"), EJE=("yes", "WELLE"))
    found = review.load_approvals([sheet], "DE")
    assert {source: mark["text"] for source, mark in found.items()} == {"CHAPA DE ACERO": "Blech", "EJE": "WELLE"}


@pytest.mark.parametrize("rows, lang, message", [
    ({"EJE": ("yes", "WELLE")}, "FR", "are in DE and this run is into FR"),
    ({"CHAPA DE ACERO": (None, "Blech"), "EJE": ("yes", "WELLE")}, "DE", "row 4: corrected but not marked"),
    ({"EJE\n10_mm": ("yes", "WELLE 12 mm")}, "DE", "row 5: "),
    ({}, "DE", "no approved labels"),
])
def test_a_sheet_that_cannot_be_used_alone(files, rows, lang, message):
    _fill(files[1], **rows)
    with pytest.raises(review.ReviewError, match=message):
        review.load_approvals([files[1]], lang)


def test_a_sheet_and_a_manifest_that_disagree(files, tmp_path):
    _fill(files[1], CHAPA_DE_ACERO=("yes", "Blech"))
    other = _write(tmp_path / "other.json", _label("1", "CHAPA DE ACERO", "STAHLBLECH"))
    review.main(["approve", other, "--all"])
    with pytest.raises(review.ReviewError, match="settle it first"):
        review.load_approvals([other, files[1]], "DE")


def test_a_sheet_of_a_demo_run_is_not_a_translation(tmp_path):
    from cadlingua.review_sheet import write_sheet
    manifest = json.loads(Path(_write(tmp_path / "d.json", _label("1", "EJE", "[DE] EJE"), demo=True)).read_text("utf-8"))
    sheet = tmp_path / "d.xlsx"
    write_sheet(sheet, manifest)
    _fill(sheet, EJE=("yes",))
    with pytest.raises(review.ReviewError, match="demo mode"):
        review.load_approvals([sheet], "DE")
    assert review.load_approvals([sheet], "DE", allow_demo=True)["EJE"]["text"] == "[DE] EJE"
