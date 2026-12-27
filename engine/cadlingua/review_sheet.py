"""The review as an Excel sheet: one row per different text, to approve or correct without typing handles.

`write_sheet` makes it from a manifest and `read_sheet` returns what the person marked, as
[(labels, text)]. The hidden column with the handles ties a row to its labels; the original is compared
too, so the sheet of another drawing is refused.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from .manifest import NEEDS_REVIEW, TRANSLATED

HEADERS = ("Approve? (yes)", "Original", "Translation (correct it here)", "Look at it because", "Labels", "Where", "Handles")
WIDTHS = (15, 45, 45, 34, 8, 24, 10)
YES = {"yes", "y", "x", "ok", "true", "si", "sí", "s", "ja", "j", "oui"}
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
    sheet.append(HEADERS)
    for (original, final, why), labels in sorted(rows.items(), key=lambda row: not row[0][2]):
        where = ", ".join(dict.fromkeys(str(label.get("container", "")) for label in labels))
        sheet.append(["", "", "", why, len(labels), _clean(where)[:200], " ".join(map(_name, labels))])
        for column, text in ((2, original), (3, final)):
            cell = sheet.cell(sheet.max_row, column)
            cell.value, cell.data_type = _clean(text), "s"        # never a formula, a date or a number
            cell.number_format = "@"
    for cell in sheet[1]:
        cell.font, cell.fill = Font(bold=True), PatternFill("solid", fgColor="DDE6EE")
    for row in sheet.iter_rows():
        for cell in row:
            cell.alignment = Alignment(wrap_text=True, vertical="top")
    for letter, width in zip("ABCDEFG", WIDTHS):
        sheet.column_dimensions[letter].width = width
    sheet.column_dimensions["G"].hidden = True
    sheet.freeze_panes = "A2"
    if rows:
        choice = DataValidation(type="list", formula1='"yes"', allow_blank=True, showErrorMessage=False)
        choice.add(f"A2:A{len(rows) + 1}")
        sheet.add_data_validation(choice)
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    book.save(target)
    return len(rows)


def read_sheet(path: str | Path, manifest: dict[str, Any]) -> tuple[list[tuple[list[dict[str, Any]], str]], list[int]]:
    """([(labels, approved text)], rows that were corrected but not marked `yes`)."""
    from openpyxl import load_workbook

    from .review import ReviewError, visible_text

    try:
        sheet = load_workbook(path).worksheets[0]
    except Exception as exc:       # not a workbook, damaged, or not there: openpyxl raises a dozen types
        raise ReviewError(f"{path}: cannot be read as an Excel sheet ({exc})") from exc
    rows = sheet.iter_rows(values_only=True)
    if tuple(next(rows, ()))[:len(HEADERS)] != HEADERS:
        raise ReviewError(f"{path}: not a sheet made by `cadlingua-review sheet`")
    by_name = {_name(label): label for label in manifest["labels"]}
    chosen, forgotten, problems = [], [], []
    for number, row in enumerate(rows, start=2):
        decision, original, text, _, _, _, names = ("" if value is None else str(value).strip() for value in row[:7])
        if not names:
            continue
        labels = [by_name.get(name) for name in names.split()]
        if any(label is None or _clean(visible_text(label, "original")) != original for label in labels):
            problems.append(f"row {number}: it is not in this manifest; is the sheet from another drawing or run?")
        elif decision.lower() in YES:
            if text:
                chosen.append((labels, text))
            else:
                problems.append(f"row {number}: marked `{decision}` without a translation "
                                f"(to keep {original!r} as it is, write it in that column)")
        elif decision and decision.lower() not in ("no", "n", "false"):
            problems.append(f"row {number}: {decision!r} is not an answer: write yes, or leave it empty")
        elif not decision and text != (_clean(visible_text(labels[0], "final")) if labels[0]["changed"] else ""):
            forgotten.append(number)
    if problems:
        raise ReviewError("nothing was approved:\n  " + "\n  ".join(problems))
    return chosen, forgotten
