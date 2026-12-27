"""The review sheet in the web app: download it with the drawing, fill it in, upload it with the drawing."""
from __future__ import annotations

import io
import json
import sys
import zipfile
from pathlib import Path

import pytest
from openpyxl import load_workbook

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_require_complete_api import PIECE, _client  # noqa: E402

SECTION = PIECE.parent / "web" / "EXA-CIV-SEC-001.dxf"
URL = "/api/translate?manifest=review"


def _send(client, sheet: bytes | None = None, name: str = "piece.review.xlsx", target: str = "DE", url: str = URL, drawing: Path = PIECE):
    files = {"file": (drawing.name, drawing.read_bytes(), "application/dxf")}
    if sheet is not None:
        files["review"] = (name, sheet, "application/octet-stream")
    return client.post(url, files=files, data={"target_lang": target})


def _unzip(response) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        return {name: archive.read(name) for name in archive.namelist()}


def _fill(sheet: bytes, **texts) -> bytes:
    book = load_workbook(io.BytesIO(sheet))
    for row in book.active.iter_rows(min_row=2):
        row[0].value = "yes"
        row[2].value = texts.get(str(row[1].value).replace(" ", "_"), row[2].value or row[1].value)
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


@pytest.fixture(scope="module")
def client():
    return _client()


@pytest.fixture(scope="module")
def sheet(client):
    first = _send(client)
    assert first.status_code == 200 and first.headers["X-Coverage"] == "needs_review"
    assert "X-Reused-Approvals" not in first.headers
    return _unzip(first)["demo_piece_es_DE.review.xlsx"]


def test_the_reviewed_sheet_settles_the_drawing(client):
    first = _send(client, drawing=SECTION)
    assert first.headers["X-Labels-Needs-Review"] == "10"
    second = _send(client, _fill(_unzip(first)["EXA-CIV-SEC-001_DE.review.xlsx"], DATE="DATUM"), drawing=SECTION)
    assert second.headers["X-Labels-Needs-Review"] == "0" and second.headers["X-Coverage"] == "complete"
    assert b"DATUM" in _unzip(second)["EXA-CIV-SEC-001_DE.dxf"]


def test_a_correction_reaches_the_drawing_and_a_tolerance_still_needs_a_look(client, sheet):
    second = _send(client, _fill(sheet, CHAPA_DE_ACERO="STAHLBLECH"))
    assert second.status_code == 200, second.text[:300]
    assert second.headers["X-Coverage"] == "needs_review" and second.headers["X-Reused-Approvals"] == "1"
    files = _unzip(second)
    assert b"STAHLBLECH" in files["demo_piece_es_DE.dxf"] and b"[DE] CHAPA DE ACERO" not in files["demo_piece_es_DE.dxf"]
    labels = json.loads(files["demo_piece_es_DE.dxf.manifest.json"])["labels"]
    assert "STAHLBLECH" in [label["approved"]["text"] for label in labels if "approved" in label]


@pytest.mark.parametrize("change, status, message", [
    ({"name": "notes.txt"}, 415, "must be an .xlsx"),
    ({"sheet": b"not a workbook"}, 400, "piece.review.xlsx: cannot be read"),
    ({"target": "FR"}, 400, "are in DE and this run is into FR"),
])
def test_a_sheet_that_cannot_be_used_translates_nothing(client, sheet, change, status, message):
    answer = _send(client, **{"sheet": _fill(sheet), **change})
    assert answer.status_code == status and message in answer.text, answer.text[:300]
    assert "cadlingua_" not in answer.text, "no path of the server"


def test_the_page_offers_both_steps(client):
    page, script = client.get("/").text, client.get("/static/app.js").text
    assert 'id="sheet"' in page and 'id="review"' in page
    assert 'fd.append("review"' in script and "X-Reused-Approvals" in script
