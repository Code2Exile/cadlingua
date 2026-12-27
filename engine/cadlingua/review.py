"""`cadlingua-review`: mark labels of a manifest as approved, and export the approved ones as TMX.

`translated` means a machine did it. A translation memory made of that would repeat its mistakes, so
only what a person approved is exported. The mark lives in the manifest, on the label:

    "approved": {"text": "Stahlblech", "at": "2026-12-27T10:00:00Z", "by": "IF"}

`text` is what a reader sees (no MTEXT format codes). It can be a correction (`--text`): that changes
the memory, not the drawing.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import __version__
from .inventory import MULTILEADER_TYPES
from .manifest import NEEDS_REVIEW, SCHEMA, TRANSLATED, write_manifest
from .mtext import mtext_plain
from .postconditions import label_problem
from .review_sheet import read_approvals, read_sheet, write_sheet

_LANG_RX = re.compile(r"[A-Za-z]{2,3}(-[A-Za-z0-9]{2,8})*")
_NOT_XML_RX = re.compile("[^\t\n\r\u0020-\uD7FF\uE000-\uFFFD\U00010000-\U0010FFFF]")


class ReviewError(ValueError):
    """Something the user has to fix; the message is the whole output."""


def visible_text(label: dict[str, Any], key: str) -> str:
    """The text of a label as it is read, without MTEXT format codes."""
    raw = label.get(key) or ""
    kind, name = label["entity_type"], label["field"]
    has_codes = kind == "MTEXT" or (kind in MULTILEADER_TYPES and name == "content")   # as in inventory.py
    return (mtext_plain(raw) if has_codes else raw).strip()


def load_manifest(path: str | Path) -> dict[str, Any]:
    try:
        manifest = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ReviewError(f"{path}: cannot be read as a manifest ({exc})") from exc
    if not isinstance(manifest, dict) or manifest.get("schema") != SCHEMA:
        raise ReviewError(f"{path}: not a CADlingua manifest ({SCHEMA})")
    if manifest.get("demo"):
        raise ReviewError(f"{path}: made in demo mode, nothing in it is a translation")
    if manifest.get("delivery") != "delivered":
        raise ReviewError(f"{path}: the drawing was not delivered (delivery: {manifest.get('delivery')})")
    return manifest


def stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _name(label: dict[str, Any]) -> str:
    return f"{label['handle']}:{label['field']}"


def _find(manifest: dict[str, Any], wanted: str) -> dict[str, Any]:
    """The label of `HANDLE`, or `HANDLE:field` when an entity has more than one."""
    handle, _, name = wanted.partition(":")
    found = [label for label in manifest["labels"]
             if label["handle"].upper() == handle.upper() and name in ("", label["field"])]
    if not found:
        raise ReviewError(f"{wanted}: no such label in the manifest")
    if len(found) > 1:
        raise ReviewError(f"{wanted}: several labels, name one: {', '.join(map(_name, found))}")
    return found[0]


def approve(manifest: dict[str, Any], *, labels: list[str] = (), every: bool = False,
            text: str | None = None, by: str | None = None, undo: bool = False) -> list[dict[str, Any]]:
    """Mark (or, with `undo`, unmark) labels; return the ones that changed.

    `every` takes the labels in state `translated` that are not safety text. Safety text and
    `needs_review` have to be named one by one: that is what the review is for.
    """
    if every:
        chosen = [label for label in manifest["labels"]
                  if ("approved" in label if undo else
                      label["state"] == TRANSLATED and label["changed"]
                      and not label.get("safety") and "approved" not in label)]
    else:
        chosen = [_find(manifest, wanted) for wanted in labels]
    if undo:
        return [label for label in chosen if label.pop("approved", None)]

    return _mark([(label, text) for label in chosen], by)


def _mark(chosen: list[tuple[dict[str, Any], str | None]], by: str | None) -> list[dict[str, Any]]:
    """Mark each label with its text (None: the one it has). All are checked before any is marked."""
    now = stamp()
    marks = []
    for label, text in chosen:
        if label["state"] not in (TRANSLATED, NEEDS_REVIEW):
            raise ReviewError(f"{_name(label)}: its state is {label['state']}, there is no translation to approve")
        if text is None and not label["changed"]:
            raise ReviewError(f"{_name(label)}: it was kept as it was; give its translation with --text")
        source = visible_text(label, "original")
        target = visible_text(label, "final") if text is None else text.strip()
        problem = label_problem(source, target, source, target)
        if problem:
            raise ReviewError(f"{_name(label)}: {problem[1]}")
        marks.append({"text": target, "at": now, **({"by": by} if by else {})})
    for (label, _), mark in zip(chosen, marks):
        label["approved"] = mark
    return [label for label, _ in chosen]


def approved_pairs(manifests: dict[str, dict[str, Any]]) -> tuple[str, dict[str, dict[str, Any]]]:
    """Target language and {source text: approval} over several manifests (by path)."""
    targets = {str(manifest.get("target_lang") or "").upper() for manifest in manifests.values()}
    if len(targets) != 1:
        raise ReviewError(f"these manifests have different target languages: {', '.join(sorted(targets))}")
    pairs: dict[str, dict[str, Any]] = {}
    where: dict[str, str] = {}
    conflicts = []
    for path, manifest in manifests.items():
        for label in manifest["labels"]:
            mark = label.get("approved")
            if not mark:
                continue
            source, here = visible_text(label, "original"), f"{Path(path).name} {_name(label)}"
            if _NOT_XML_RX.search(source + mark["text"]):
                raise ReviewError(f"{here}: it has a control character that XML does not allow")
            if source not in pairs:
                pairs[source], where[source] = mark, here
            elif pairs[source]["text"] != mark["text"]:
                conflicts.append(f"  {source!r}: {pairs[source]['text']!r} ({where[source]}) / {mark['text']!r} ({here})")
    if conflicts:
        raise ReviewError("the same text was approved with different translations; settle them first:\n"
                          + "\n".join(conflicts))
    return targets.pop(), pairs


def load_approvals(paths, target_lang: str, *, allow_demo: bool = False) -> dict[str, dict[str, Any]]:
    """{source text: approval} of earlier manifests or filled-in sheets (.xlsx), for a run into `target_lang`."""
    sheets = [path for path in paths if str(path).lower().endswith(".xlsx")]
    manifests = {str(path): load_manifest(path) for path in paths if path not in sheets}
    found = [("the manifests", *approved_pairs(manifests))] if manifests else []
    found += [(str(path), *read_approvals(path, allow_demo=allow_demo)) for path in sheets]
    pairs: dict[str, dict[str, Any]] = {}
    for where, lang, approved in found:
        if lang.upper() != target_lang.upper():
            raise ReviewError(f"{where}: the approved translations are in {lang.upper()} and this run is into {target_lang}")
        for source, mark in approved.items():
            if pairs.setdefault(source, mark)["text"] != mark["text"]:
                raise ReviewError(f"{where}: {source!r} is approved as {mark['text']!r} here and as "
                                  f"{pairs[source]['text']!r} in another file; settle it first")
    if not pairs:
        raise ReviewError("no approved labels: mark them first (`yes` in the sheet, or `cadlingua-review approve`)")
    return pairs


def write_tmx(path: str | Path, source_lang: str, target_lang: str, pairs: dict[str, dict[str, Any]]) -> Path:
    lang = "{http://www.w3.org/XML/1998/namespace}lang"
    root = ET.Element("tmx", version="1.4")
    ET.SubElement(root, "header", {
        "creationtool": "CADlingua", "creationtoolversion": __version__, "segtype": "block",
        "o-tmf": SCHEMA, "adminlang": "en", "srclang": source_lang, "datatype": "plaintext"})
    body = ET.SubElement(root, "body")
    for source, mark in pairs.items():
        attributes = {"creationdate": re.sub(r"[-:]", "", mark["at"])}
        if mark.get("by"):
            attributes["creationid"] = mark["by"]
        unit = ET.SubElement(body, "tu", attributes)
        for code, text in ((source_lang, source), (target_lang, mark["text"])):
            ET.SubElement(ET.SubElement(unit, "tuv", {lang: code}), "seg").text = text
    ET.indent(root)
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(target.name + ".tmp")
    ET.ElementTree(root).write(tmp, encoding="utf-8", xml_declaration=True)
    tmp.replace(target)
    return target


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="cadlingua-review", description="Approve labels of a manifest and export the approved ones as TMX.")
    commands = parser.add_subparsers(dest="command", required=True)

    mark = commands.add_parser("approve", help="Mark labels as approved by a person")
    mark.add_argument("manifest", help="<drawing>.manifest.json")
    which = mark.add_mutually_exclusive_group(required=True)
    which.add_argument("--all", action="store_true",
                       help="Every label in state `translated`, except safety text")
    which.add_argument("--label", action="append", metavar="HANDLE[:FIELD]", default=[],
                       help="One label; repeat for more. The only way for `needs_review` and safety text")
    which.add_argument("--sheet", metavar="FILE.xlsx", help="The rows marked `yes` in the Excel sheet of `cadlingua-review sheet`")
    mark.add_argument("--text", help="Approve this translation instead (one --label). The drawing does not change")
    mark.add_argument("--by", help="Who approves. It is written in the manifest and in the TMX")
    mark.add_argument("--undo", action="store_true", help="Remove the mark instead")

    table = commands.add_parser("sheet", help="Write the labels to review as an Excel sheet")
    table.add_argument("manifest", help="<drawing>.manifest.json")
    table.add_argument("-o", "--output", help="Output .xlsx file. Defaults to <drawing>.review.xlsx next to the manifest")

    export = commands.add_parser("tmx", help="Write the approved labels as TMX 1.4")
    export.add_argument("manifests", nargs="+", metavar="manifest")
    export.add_argument("--source", required=True, help="Language of the originals, e.g. ES (the manifest does not record it)")
    export.add_argument("-o", "--output", required=True, help="Output .tmx file")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "approve":
            if args.text is not None and (len(args.label) != 1 or args.undo):
                parser.error("--text goes with exactly one --label")
            if args.sheet and args.undo:
                parser.error("--undo goes with --label or --all")
            manifest = load_manifest(args.manifest)
            if args.sheet:
                rows, forgotten = read_sheet(args.sheet, manifest)
                changed = _mark([(label, text) for labels, text in rows for label in labels], args.by)
                if forgotten:
                    print(f"WARNING: corrected but not marked `yes`, so not approved: row {', '.join(map(str, forgotten))}",
                          file=sys.stderr)
            else:
                changed = approve(manifest, labels=args.label, every=args.all, text=args.text, by=args.by, undo=args.undo)
            if changed:
                write_manifest(args.manifest, manifest)
            total = sum("approved" in label for label in manifest["labels"])
            print(f"{len(changed)} {'unmarked' if args.undo else 'approved'}, {total} approved in total")
            pending = [_name(label) for label in manifest["labels"] if "approved" not in label
                       and (label["state"] == NEEDS_REVIEW or label["state"] == TRANSLATED and label.get("safety"))]
            if pending and not args.undo:
                print(f"To review one by one with --label: {', '.join(pending)}")
        elif args.command == "sheet":
            output = Path(args.output or re.sub(r"(\.manifest)?\.json$", "", args.manifest) + ".review.xlsx")
            if output.suffix.lower() != ".xlsx":
                raise ReviewError(f"{output}: the output must end in .xlsx")
            if not args.output and output.exists():
                raise ReviewError(f"{output} exists and may hold your review; give another name with -o")
            count = write_sheet(output, load_manifest(args.manifest))
            print(f"{count} different texts to review written to {output}")
        else:
            if not args.output.lower().endswith(".tmx"):
                raise ReviewError(f"{args.output}: the output must end in .tmx")
            if not _LANG_RX.fullmatch(args.source):
                raise ReviewError(f"--source {args.source}: not a language code")
            target_lang, pairs = approved_pairs({path: load_manifest(path) for path in args.manifests})
            if not pairs:
                raise ReviewError("no approved labels: mark them first with `cadlingua-review approve`")
            written = write_tmx(args.output, args.source.upper(), target_lang, pairs)
            print(f"{len(pairs)} approved translations {args.source.upper()} -> {target_lang} written to {written}")
    except (ReviewError, OSError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
