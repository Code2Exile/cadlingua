"""The dimensions of a drawing as data: read from labels and measured on DIMENSION entities."""
from __future__ import annotations

import sys
from pathlib import Path

import ezdxf
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cadlingua import dimensions, extraction_log  # noqa: E402

CORPUS = Path(__file__).resolve().parents[2] / "public_corpus"


@pytest.mark.parametrize("text, expected", [
    ("%%c12", [{"kind": "diameter", "value": 12.0}]),
    ("4x Ø12,5 H7", [{"kind": "diameter", "value": 12.5, "count": 4, "fit": "H7"}]),
    ("Ø20 ±0.1 mm", [{"kind": "diameter", "value": 20.0, "tolerance": [-0.1, 0.1], "unit": "mm"}]),
    ("R5", [{"kind": "radius", "value": 5.0}]),
    ("4 TORNILLOS M8x1.25", [{"kind": "thread", "value": 8.0, "pitch": 1.25}]),
    ("ESCALA 1:20", [{"kind": "scale", "value": 0.05}]),
    (r"27\U+00B0", [{"kind": "angular", "value": 27.0, "unit": "deg"}]),
    ("25 +0.2/-0.1", [{"kind": "length", "value": 25.0, "tolerance": [-0.1, 0.2]}]),
    ("CHAPA 10 mm R3", [{"kind": "length", "value": 10.0, "unit": "mm"}, {"kind": "radius", "value": 3.0}]),
    # Not sizes: an item number, a code, an area, a temperature, a flow, a time, a sheet number.
    ("12", []), ("DEMO-R5-A", []), ("25 M2", []), ("80 °C", []), ("12 m3/h", []), ("10:30", []), ("1/1", []),
])
def test_sizes_written_in_a_label(text, expected):
    assert dimensions.written_sizes(text) == expected


def test_measured_dimensions_of_a_real_drawing():
    head, *rows = extraction_log.read_drawing(CORPUS / "web" / "omd-plan-2018.dxf")
    assert head["unit"] == "mm" and head["dimensions"] == 8
    measured = {row["handle"]: (row["kind"], row["value"], row["unit"], row["text"], row["agrees"])
                for row in rows if row["type"] == "dimension"}
    assert measured == {
        "2E1": ("linear", 10000.0, "mm", "10000", True), "2EF": ("linear", 6000.0, "mm", "6000", True),
        "2FC": ("linear", 4000.0, "mm", "4000", True), "309": ("aligned", 3605.551275, "mm", "3605,55", True),
        "317": ("radius", 1000.0, "mm", "R1000", True), "329": ("diameter", 2000.0, "mm", "Ø2000", True),
        "33F": ("angular", 26.565051, "deg", "27°", True), "357": ("ordinate", 6000.0, "mm", "6000", True)}


@pytest.mark.parametrize("text, override, agrees, extra", [
    ("<>", {}, True, {}),
    ("60", {}, False, {"override": "60"}),                                 # typed over: 50 on the drawing
    ("50 TIP.", {}, True, {"override": "50 TIP."}),
    ("VER DETALLE", {}, None, {"override": "VER DETALLE"}),
    (" ", {}, None, {"override": " ", "text": None}),
    ("<>", {"dimlfac": 10.0}, True, {"scale_factor": 10.0, "text": "500"}),     # detail drawn 10 times smaller
    ("500", {"dimlfac": -10.0}, None, {"scale_factor": -10.0}),
    ("50", {"dimtol": 1, "dimtp": 0.2, "dimtm": 0.1}, True, {"tolerance": [-0.1, 0.2]}),
])
def test_what_is_written_against_what_is_measured(tmp_path, text, override, agrees, extra):
    doc = ezdxf.new("R2018", setup=True, units=4)
    doc.modelspace().add_linear_dim(base=(0, 10), p1=(0, 0), p2=(50, 0), text=text, dimstyle="EZDXF",
                                    override={"dimlfac": 1.0, **override}).render()
    path = tmp_path / "d.dxf"
    doc.saveas(path)
    row, = [row for row in extraction_log.read_drawing(path) if row["type"] == "dimension"]
    assert (row["kind"], row["value"], row["agrees"]) == ("linear", 50.0, agrees)
    assert {key: row[key] for key in extra} == extra


def test_thousands_separator_is_not_a_disagreement():
    assert dimensions._agrees("1.234", 1234.0, 0) and dimensions._agrees("1.234", 1.234, 0)
    assert dimensions._agrees("1.234", 1300.0, 0) is False


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))
