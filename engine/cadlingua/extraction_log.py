"""`cadlingua-log`: everything the engine reads from a drawing, one JSON object per line, and its analysis.

    cadlingua-log write plan.dxf --manifest plan_DE.dxf.manifest.json -o run1.jsonl
    cadlingua-log analyze run2.jsonl --before run1.jsonl

It reads the drawing on its own, after the fact: translating does not get slower. Each line is one of

  drawing     the file, its hash, its declared unit, the engine version
  label       text raw and as read, where it is (container, layer, position), how it is written
              (style, font, height, colour, format codes), the sizes it states, and, with its
              manifest, what the engine did with it
  dimension   a DIMENSION entity: kind, value from the geometry, unit, tolerance, text shown

`analyze` looks for the marks of a bad extraction and compares two runs over the same drawings.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

import ezdxf
from ezdxf import units

from . import __version__
from .dimensions import measured, readable, written_sizes
from .inventory import ANON_DIMENSION, DIMENSION_TYPES, Inventory
from .manifest import SCHEMA as MANIFEST_SCHEMA
from .manifest import sha256_of
from .mtext import tokenize_mtext
from .review import visible_text

SCHEMA = "cadlingua.log/1"
EXAMPLES = 5
_OUTCOME = ("state", "reason", "final", "safety", "adjustments", "detail")
_MOJIBAKE = ("\ufffd", "Ã", "Â°", "â€")


class LogError(ValueError):
    """Something the user has to fix; the message is the whole output."""


def _attribute(entity, name: str) -> Any:
    """A DXF attribute, or None: ezdxf raises for the ones the entity type does not have."""
    try:
        return entity.dxf.get(name, None)
    except (ezdxf.DXFError, AttributeError):
        return None


def _point(entity) -> list[float] | None:
    """Where the text is, in the coordinates of its container."""
    point = None
    if entity.dxftype() in ("TEXT", "ATTRIB", "ATTDEF") and (_attribute(entity, "halign") or _attribute(entity, "valign")):
        point = _attribute(entity, "align_point")        # aligned text: `insert` is only a cache
    if point is None:
        point = _attribute(entity, "text_midpoint" if entity.dxftype() in DIMENSION_TYPES else "insert")
    if point is None:
        mtext = getattr(getattr(entity, "context", None), "mtext", None)
        point = getattr(mtext, "insert", None)
    return [round(float(value), 4) for value in tuple(point)[:2]] if point is not None else None


def _format(slot, raw: str, fonts: dict[str, str]) -> dict[str, Any]:
    found = {name: _attribute(slot.entity, name) for name in ("style", "height", "width", "rotation", "color")}
    found["height"] = _attribute(slot.entity, "char_height") or found["height"]
    found["font"] = fonts.get(str(found["style"]).lower())
    if slot.kind == "mtext":
        # The codes that say how it looks (\\H, \\C, \\f, \\S...), each one once.
        codes = {token["raw"][:2] for token in tokenize_mtext(raw)
                 if len(token["raw"]) > 1 and token["raw"][1] not in "\\{}~U"}
        found["codes"] = "".join(sorted(code[1] for code in codes)) or None
    return {key: round(value, 4) if isinstance(value, float) else value
            for key, value in found.items() if value not in (None, 0, 0.0)}


def read_drawing(path: str | Path, manifests: dict[str, dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """Every line of the log for one drawing. `manifests` goes by the hash of the drawing."""
    path = Path(path)
    sha = sha256_of(path)
    doc = ezdxf.readfile(str(path))
    manifest = (manifests or {}).get(sha)
    outcome = {(label["handle"], label["field"]): label for label in (manifest or {}).get("labels", [])}
    unit = units.decode(doc.header.get("$INSUNITS", 0))
    fonts = {style.dxf.name.lower(): style.dxf.get("font", "") for style in doc.styles}
    drawing = sha[:16]

    labels = []
    for slot in Inventory(doc):
        raw = slot.read()
        text = readable(slot.visible(raw))
        row = {"type": "label", "drawing": drawing, "handle": slot.handle, "field": slot.field,
               "entity": slot.entity_type, "container": slot.container, "layer": _attribute(slot.entity, "layer"),
               "at": _point(slot.entity), "raw": raw, "text": text}
        if row["raw"] == text:
            del row["raw"]                          # said once
        looks = _format(slot, raw or "", fonts)
        if looks:
            row["format"] = looks
        if slot.note:
            row["note"] = slot.note
        # The text drawn for a dimension is not a size apart: the `dimension` line has it.
        sizes = [] if slot.container_kind == ANON_DIMENSION or slot.entity_type in DIMENSION_TYPES else written_sizes(text)
        if sizes:
            row["sizes"] = sizes
        done = outcome.get(slot.key)
        if done:
            row.update({key: done[key] for key in _OUTCOME if done.get(key) and (key != "final" or done["changed"])})
        labels.append(row)

    names = {layout.block_record.dxf.name: f"layout:{layout.name}" for layout in doc.layouts}
    dimensions = [{"type": "dimension", "drawing": drawing, "handle": str(entity.dxf.handle),
                   "container": names.get(block.name, f"block:{block.name}"),
                   "layer": entity.dxf.get("layer", "0"), "at": _point(entity), **measured(entity, unit)}
                  for block in doc.blocks for entity in block if entity.dxftype() in DIMENSION_TYPES]
    head = {"type": "drawing", "schema": SCHEMA, "engine_version": __version__, "drawing": drawing,
            "file": path.name, "unit": unit, "labels": len(labels), "dimensions": len(dimensions)}
    if manifest:
        head.update(target_lang=manifest.get("target_lang"), demo=bool(manifest.get("demo")),
                    delivery=manifest.get("delivery"), manifest_engine=manifest.get("engine_version"))
    return [head, *labels, *dimensions]


# -- analysis ---------------------------------------------------------------------------------

def _problems(rows: list[dict[str, Any]]) -> dict[str, list[str]]:
    """{what looks wrong: [where]}. Each one is a place to look at, not a verdict."""
    files = {row["drawing"]: row["file"] for row in rows if row["type"] == "drawing"}
    target = {row["drawing"]: row.get("target_lang") for row in rows if row["type"] == "drawing"}
    demo = {row["drawing"] for row in rows if row["type"] == "drawing" and row.get("demo")}
    found: dict[str, list[str]] = defaultdict(list)
    answers: dict[tuple, dict[str, str]] = defaultdict(dict)
    for row in rows:
        if row["type"] == "drawing":
            continue
        where = f"{files.get(row['drawing'], row['drawing'])} {row['handle']}"
        text = row.get("text") or ""
        if row["type"] == "dimension":
            if row.get("agrees") is False:
                found["dimension: the number written is not the one measured"].append(
                    f"{where}: {text!r}, measures {row['value']}")
            if row.get("value") is None:
                found["dimension: value not read"].append(where)
            continue
        if not text:
            found["label: text not read"].append(f"{where} ({row.get('note') or row['entity']})")
        if "\\" in text or "%%" in text:
            found["label: a format code was read as text"].append(f"{where}: {text!r}")
        if any(mark in text for mark in _MOJIBAKE):
            found["label: broken characters (encoding)"].append(f"{where}: {text!r}")
        if row.get("state") in ("failed", "unsupported", "needs_review"):
            found[f"{row['state']}: {row.get('reason')}"].append(f"{where}: {text!r}")
        if row.get("final") and row["drawing"] not in demo:      # demo mode only adds a mark
            final = visible_text({"entity_type": row["entity"], "field": row["field"], "final": row["final"]}, "final")
            answers[(target.get(row["drawing"]), text)].setdefault(final, where)
            if len(final) > max(len(text) * 1.3, len(text) + 4):
                found["translated: over 30 % longer, may not fit"].append(f"{where}: {text!r} -> {final!r}")
    for (_, text), finals in answers.items():
        if len(finals) > 1:
            found["translated: same text, different translations"].append(
                f"{text!r}: " + " / ".join(f"{final!r} ({where})" for final, where in finals.items()))
    return dict(found)


def analyze(rows: list[dict[str, Any]]) -> dict[str, Any]:
    labels = [row for row in rows if row["type"] == "label"]
    return {"drawings": sum(row["type"] == "drawing" for row in rows), "labels": len(labels),
            "dimensions": sum(row["type"] == "dimension" for row in rows),
            "states": dict(Counter(row["state"] for row in labels if row.get("state")).most_common()),
            "problems": dict(sorted(_problems(rows).items(), key=lambda item: -len(item[1])))}


def compare(before: list[dict[str, Any]], after: list[dict[str, Any]]) -> list[str]:
    """What changed between two logs, line by line, in the drawings that are in both."""
    def by_key(rows):
        return {(row["drawing"], row["type"], row["handle"], row.get("field")): row
                for row in rows if row["type"] != "drawing"}
    files = {row["drawing"]: row["file"] for row in after if row["type"] == "drawing"}
    both = files.keys() & {row["drawing"] for row in before if row["type"] == "drawing"}
    if not both:
        raise LogError("the two logs have no drawing in common (the same file, unchanged)")
    old, new = by_key(before), by_key(after)
    changes = []
    for key in sorted((key for key in old.keys() | new.keys() if key[0] in both), key=str):
        where = f"{files[key[0]]} {key[2]} ({key[1]})"
        if key not in new:
            changes.append(f"{where}: no longer read, it was {old[key].get('text')!r}")
        elif key not in old:
            changes.append(f"{where}: read now, {new[key].get('text')!r}")
        else:
            was, now = old[key], new[key]
            fields = sorted(name for name in was.keys() | now.keys() if was.get(name) != now.get(name))
            if fields:
                changes.append(f"{where}: " + "; ".join(f"{n} {was.get(n)!r} -> {now.get(n)!r}" for n in fields))
    return changes


# -- files and command ------------------------------------------------------------------------

def write_log(path: str | Path, rows: list[dict[str, Any]]) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(target.name + ".tmp")
    tmp.write_text("".join(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n" for row in rows),
                   encoding="utf-8")
    tmp.replace(target)
    return target


def read_log(path: str | Path) -> list[dict[str, Any]]:
    try:
        rows = [json.loads(line) for line in Path(path).read_text(encoding="utf-8").split("\n") if line]
    except (OSError, ValueError) as exc:
        raise LogError(f"{path}: cannot be read as a log ({exc})") from exc
    if not rows or not isinstance(rows[0], dict) or rows[0].get("schema") != SCHEMA:
        raise LogError(f"{path}: not a CADlingua log ({SCHEMA})")
    return rows


def _load_manifests(paths: list[str]) -> dict[str, dict[str, Any]]:
    manifests = {}
    for path in paths:
        try:
            manifest = json.loads(Path(path).read_text(encoding="utf-8"))
            if manifest["schema"] != MANIFEST_SCHEMA:
                raise ValueError(manifest["schema"])
            manifests[manifest["input"]["sha256"]] = manifest
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise LogError(f"{path}: not a CADlingua manifest ({exc})") from exc
    return manifests


def _print_analysis(result: dict[str, Any], show_all: bool) -> None:
    print(f"{result['drawings']} drawings, {result['labels']} labels, {result['dimensions']} dimensions")
    if result["states"]:
        print("States: " + ", ".join(f"{state} {n}" for state, n in result["states"].items()))
    print("Nothing to look at" if not result["problems"] else "To look at:")
    for what, places in result["problems"].items():
        print(f"\n{len(places)} x {what}")
        for place in places if show_all else places[:EXAMPLES]:
            print(f"    {place}")
        if len(places) > EXAMPLES and not show_all:
            print(f"    ... and {len(places) - EXAMPLES} more (--all)")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="cadlingua-log", description="Log everything read from DXF drawings, and look for faults in it.")
    commands = parser.add_subparsers(dest="command", required=True)
    write = commands.add_parser("write", help="Write the log of one or more drawings (JSON Lines)")
    write.add_argument("drawings", nargs="+", metavar="drawing.dxf", help="The original drawings, not the translated ones")
    write.add_argument("--manifest", action="append", default=[],
                       help="Manifest of a translation, to add what the engine did; repeat for more. Matched by file hash")
    write.add_argument("-o", "--output", required=True, help="Output .jsonl file (replaced if it exists)")
    look = commands.add_parser("analyze", help="Look for the marks of a bad extraction")
    look.add_argument("log")
    look.add_argument("--before", metavar="OLD_LOG", help="Also list what changed since this log")
    look.add_argument("--all", action="store_true", help=f"List every place, not the first {EXAMPLES}")
    look.add_argument("--json", action="store_true", help="Print the result as JSON")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "write":
            if Path(args.output).suffix.lower() != ".jsonl":
                parser.error("the output must end in .jsonl")
            manifests, rows = _load_manifests(args.manifest), []
            for drawing in args.drawings:
                rows += read_drawing(drawing, manifests)
            unused = set(manifests) - {sha256_of(drawing) for drawing in args.drawings}
            if unused:
                raise LogError("a manifest belongs to none of these drawings (they must be the originals, unchanged)")
            write_log(args.output, rows)
            print(f"{len(rows)} lines written to {args.output}")
        else:
            rows = read_log(args.log)
            result = analyze(rows)
            if args.before:
                result["changes"] = compare(read_log(args.before), rows)
            if args.json:
                print(json.dumps(result, ensure_ascii=False, indent=2))
            else:
                _print_analysis(result, args.all)
                if args.before:
                    changes = result["changes"]
                    print(f"\n{len(changes)} changes since {args.before}")
                    for change in changes if args.all else changes[:4 * EXAMPLES]:
                        print(f"    {change}")
                    if len(changes) > 4 * EXAMPLES and not args.all:
                        print(f"    ... and {len(changes) - 4 * EXAMPLES} more (--all)")
    except (LogError, OSError, ezdxf.DXFError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
