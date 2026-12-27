"""The review as an Excel sheet: one row per different text, to approve or correct without typing handles.

`write_sheet` makes it from a manifest and `read_sheet` returns what the person marked, as
[(labels, text)]. The hidden column with the handles ties a row to its labels; the original is compared
too, so the sheet of another drawing is refused. `read_approvals` needs no manifest: it returns
{original: approval}, to translate again with. The target language travels in the
header of a hidden column: LibreOffice rewrites the file properties when it saves.
"""
from __future__ import annotations

import json
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .manifest import NEEDS_REVIEW, TRANSLATED

HEADERS = ("Approve? (yes)", "Original", "Translation (correct it here)", "Look at it because", "Labels", "Where", "Handles",
           "Proposed")
WIDTHS = (15, 45, 45, 34, 8, 24, 10, 10)
YES = {"yes", "y", "x", "ok", "true", "si", "sí", "s", "ja", "j", "oui"}
NO = {"no", "n", "false", "nein", "non"}
MAX_UNPACKED = 100 * 1024 * 1024      # bytes: a sheet of a very large drawing is a few MB
WHY = {
    "two_letter_label": "two letters: kept, it may be a word",
    "short_uppercase_word": "short word: kept, it may be a code",
    "short_label": "short text: kept, it may be a word",
    "already_in_target_language": "kept: it looks already translated",
    "cad_escape_with_text": "kept: it has an AutoCAD %% code",
    "unchanged_by_translator": "the translator returned the same text",
    "safety_text": "safety text",
    "stacked_tolerance_flattened": "a stacked tolerance is now on one line: look at the drawing",
    "inline_format_moved": "format such as bold or colour moved: look at the drawing",
    "dimension_block_not_regenerated": "dimension text: look at the drawing",
    "anonymous_u_block": "in a dynamic block: look at the drawing",
    "multileader_unverified": "in a leader: look at the drawing",
}


def _name(label: dict[str, Any]) -> str:
    return f"{label['handle']}:{label['field']}"


def _clean(text: str) -> str:
    """The text as an Excel cell can hold it."""
    from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
    return ILLEGAL_CHARACTERS_RE.sub("", text.replace("\r\n", "\n"))


def write_sheet(path: str | Path, manifest: dict[str, Any]) -> int:
    """Write the labels that are not approved yet, those that need a look first; return the rows."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.worksheet.datavalidation import DataValidation

    from .review import visible_text

    rows: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
    for label in manifest["labels"]:
        if label["state"] not in (TRANSLATED, NEEDS_REVIEW) or "approved" in label:
            continue
        reasons = [label["reason"], *label.get("notes", ())] if label["state"] == NEEDS_REVIEW else []
        if label.get("safety") and "safety_text" not in reasons:
            reasons.append("safety_text")
        why = "; ".join(WHY.get(reason, reason) for reason in reasons)
        # A label that was kept has no translation yet: the cell is empty, to be filled in.
        final = visible_text(label, "final") if label["changed"] else ""
        rows.setdefault((visible_text(label, "original"), final, why), []).append(label)

    book = Workbook()
    sheet = book.active
    sheet.title = "Review"
    sheet.append([*HEADERS, json.dumps({"target_lang": manifest.get("target_lang"), "demo": bool(manifest.get("demo"))})])
    for (original, final, why), labels in sorted(rows.items(), key=lambda row: not row[0][2]):
        where = ", ".join(dict.fromkeys(str(label.get("container", "")) for label in labels))
        sheet.append(["", "", "", why, len(labels), _clean(where)[:200], " ".join(map(_name, labels)), ""])
        for column, text in ((2, original), (3, final), (8, final)):
            cell = sheet.cell(sheet.max_row, column)
            cell.value, cell.data_type = _clean(text), "s"        # never a formula, a date or a number
            cell.number_format = "@"
    for cell in sheet[1]:
        cell.font, cell.fill = Font(bold=True), PatternFill("solid", fgColor="DDE6EE")
    for row in sheet.iter_rows():
        for cell in row:
            cell.alignment = Alignment(wrap_text=True, vertical="top")
    for letter, width in zip("ABCDEFGH", WIDTHS):
        sheet.column_dimensions[letter].width = width
    for letter in "GHI":
        sheet.column_dimensions[letter].hidden = True
    sheet.freeze_panes = "A2"
    if rows:
        choice = DataValidation(type="list", formula1='"yes"', allow_blank=True, showErrorMessage=False)
        choice.add(f"A2:A{len(rows) + 1}")
        sheet.add_data_validation(choice)
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    book.save(target)
    return len(rows)


@dataclass
class _Row:
    number: int
    decision: str
    original: str
    text: str
    names: str
    proposed: str

    @property
    def approved(self) -> bool:
        return self.decision.lower() in YES

    @property
    def forgotten(self) -> bool:
        """Corrected, but neither approved nor rejected."""
        return not self.decision and self.text != self.proposed

    def problem(self) -> str | None:
        if self.approved and not self.text:
            return (f"row {self.number}: marked `{self.decision}` without a translation "
                    f"(to keep {self.original!r} as it is, write it in that column)")
        if self.decision and not self.approved and self.decision.lower() not in NO:
            return f"row {self.number}: {self.decision!r} is not an answer: write yes, or leave it empty"
        return None


def _open(path: str | Path) -> tuple[dict[str, Any], list[_Row]]:
    """What the sheet says about its run, and its rows."""
    from openpyxl import load_workbook

    from .review import ReviewError

    try:
        with zipfile.ZipFile(path) as archive:
            if sum(item.file_size for item in archive.infolist()) > MAX_UNPACKED:
                raise ValueError("too large")
        book = load_workbook(path)
        rows = book.worksheets[0].iter_rows(values_only=True)
        header = tuple(next(rows, ()))
    except Exception as exc:       # not a workbook, damaged, or not there: openpyxl raises a dozen types
        raise ReviewError(f"{path}: cannot be read as an Excel sheet ({exc})") from exc
    try:
        about = json.loads(header[len(HEADERS)])
    except (IndexError, TypeError, ValueError):
        about = None
    if header[:len(HEADERS)] != HEADERS or not isinstance(about, dict) or not about.get("target_lang"):
        raise ReviewError(f"{path}: not a sheet made by CADlingua")
    out = []
    for number, row in enumerate(rows, start=2):
        cells = ["" if value is None else str(value).strip() for value in row[:len(HEADERS)]]
        if cells[6]:
            out.append(_Row(number, *cells[:3], *cells[6:]))
    return about, out


def _refuse(problems: list[str]) -> None:
    from .review import ReviewError
    if problems:
        raise ReviewError("nothing was approved:\n  " + "\n  ".join(problems))


def read_sheet(path: str | Path, manifest: dict[str, Any]) -> tuple[list[tuple[list[dict[str, Any]], str]], list[int]]:
    """([(labels, approved text)], rows that were corrected but not marked `yes`)."""
    from .review import visible_text

    by_name = {_name(label): label for label in manifest["labels"]}
    chosen, forgotten, problems = [], [], []
    for row in _open(path)[1]:
        labels = [by_name.get(name) for name in row.names.split()]
        if any(label is None or _clean(visible_text(label, "original")) != row.original for label in labels):
            problems.append(f"row {row.number}: it is not in this manifest; is the sheet from another drawing or run?")
        elif row.problem():
            problems.append(row.problem())
        elif row.approved:
            chosen.append((labels, row.text))
        elif row.forgotten:
            forgotten.append(row.number)
    _refuse(problems)
    return chosen, forgotten


def read_approvals(path: str | Path, *, allow_demo: bool = False) -> tuple[str, dict[str, dict[str, Any]]]:
    """(target language, {original: approval}) of a filled-in sheet, without its manifest.

    Nobody is there to read a warning, so a row corrected and not marked stops it too."""
    from .postconditions import label_problem
    from .review import ReviewError, stamp

    about, rows = _open(path)
    if about.get("demo") and not allow_demo:
        raise ReviewError(f"{path}: made in demo mode, nothing in it is a translation")
    pairs: dict[str, dict[str, Any]] = {}
    where: dict[str, int] = {}
    problems = []
    for row in rows:
        problem = row.problem()
        if not problem and row.forgotten:
            problem = f"row {row.number}: corrected but not marked: write yes to approve it, or no to leave it out"
        if not problem and row.approved:
            changed = label_problem(row.original, row.text, row.original, row.text)
            if changed:
                problem = f"row {row.number}: {changed[1]}"
            elif pairs.get(row.original, {"text": row.text})["text"] != row.text:
                problem = f"row {row.number}: {row.original!r} has another translation in row {where[row.original]}"
        if problem:
            problems.append(problem)
        elif row.approved:
            pairs[row.original], where[row.original] = {"text": row.text, "at": stamp()}, row.number
    _refuse(problems)
    return str(about["target_lang"]), pairs
