"""Fingerprints of the objects of a DXF file, read from the file itself, without ezdxf.

The check before delivery compares two files written by the same writer: the original saved
without any change (the baseline) and the translated drawing. Reading both as plain DXF tags
makes the comparison independent of the library that wrote them, and comparing against a
baseline that went through the same writer avoids the false alarms of comparing with the
original file: ezdxf rewrites default-valued tags when it saves (measured on the corpus: between
2 and 245 objects per drawing differ from the original file, none from the baseline).

Every object in TABLES, BLOCKS, ENTITIES and OBJECTS is fingerprinted, by handle, or by its place
in the file when it has no handle (DXF R12). HEADER and CLASSES are not (they hold save times
and counters). The label text of an entity is left out of
its fingerprint, and so are the first height and width of an MTEXT, which are returned apart.
"""
from __future__ import annotations

import re
from hashlib import blake2b
from pathlib import Path

# Group codes that hold the label text of an entity, as in inventory._TEXT_CODES.
_TEXT_CODES = {
    "TEXT": frozenset({1}), "ATTRIB": frozenset({1}), "ATTDEF": frozenset({1}),
    "MTEXT": frozenset({1, 3}),
    "DIMENSION": frozenset({1}), "ARC_DIMENSION": frozenset({1}),
    "LARGE_RADIAL_DIMENSION": frozenset({1}),
}
_MULTILEADER = frozenset({"MULTILEADER", "MLEADER"})
_SKIPPED_SECTIONS = frozenset({"HEADER", "CLASSES"})
# ezdxf stamps its version and the time of every save: in a DICTIONARYVAR, or, in a DXF R12, in
# the XDATA of the model space block under its own application id.
_WRITER_APPID = b"EZDXF"
_WRITER_STAMP_RX = re.compile(rb"^\d+\.\d+\S* @ \d{4}-\d{2}-\d{2}T")


def raw_fingerprints(path: str | Path) -> dict[str, tuple[str, bytes, tuple]]:
    """key -> (object type, digest of its tags except label text, (MTEXT height, width)).

    The key is the handle of the object. A DXF R12 may be written without handles: an object
    that has none is keyed by its place in the file ("@ENTITIES:12"), which is the same in two
    files written by the same writer from the same document. Without that, such a drawing
    would have almost nothing to compare and would still pass.
    """
    with open(path, "rb") as handle_:
        lines = handle_.read().split(b"\n")
    if lines and lines[0].startswith(b"AutoCAD Binary DXF"):
        raise ValueError("binary DXF: the file cannot be read tag by tag")

    objects: dict[str, tuple[str, bytes, tuple]] = {}
    section = None
    kind = None
    digest = None
    handle = None
    extra = [None, None]
    text_codes: frozenset = frozenset()
    expect_section_name = False
    position = 0                # of the object inside its section
    writer_xdata = False        # inside the XDATA group where ezdxf stamps an R12 file

    def close() -> None:
        if digest is not None and section not in _SKIPPED_SECTIONS:
            key = handle if handle is not None else f"@{section}:{position}"
            objects[key] = (kind, digest.digest(), (extra[0], extra[1]))

    for index in range(0, len(lines) - 1, 2):
        code = lines[index].strip()
        value = lines[index + 1].rstrip(b"\r")
        if code == b"0":
            close()
            kind = value.strip().decode("ascii", "replace")
            digest = blake2b(digest_size=8)
            handle = None
            extra = [None, None]
            text_codes = _TEXT_CODES.get(kind, frozenset())
            expect_section_name = kind == "SECTION"
            writer_xdata = False
            position += 1
            if kind in ("SECTION", "ENDSEC", "EOF"):
                digest = None
                position = 0
                if kind == "ENDSEC":
                    section = None
            continue
        if expect_section_name and code == b"2":
            section = value.strip().decode("ascii", "replace")
            expect_section_name = False
            continue
        if digest is None or section in _SKIPPED_SECTIONS:
            continue
        try:
            number = int(code)
        except ValueError:
            continue
        if handle is None and (number == 5 or (number == 105 and kind == "DIMSTYLE")):
            handle = value.strip().decode("ascii", "replace")
        if number in text_codes:
            continue
        if kind == "MTEXT" and number == 40 and extra[0] is None:
            extra[0] = _number(value)
            continue
        if kind == "MTEXT" and number == 41 and extra[1] is None:
            extra[1] = _number(value)
            continue
        if kind in _MULTILEADER and number == 304 and not value.rstrip().endswith(b"{"):
            continue        # the MTEXT content; "LEADER_LINE{" is structure and stays in
        if kind == "DICTIONARYVAR" and number == 1 and _WRITER_STAMP_RX.match(value.strip()):
            continue
        if number == 1001:
            writer_xdata = value.strip() == _WRITER_APPID
        elif writer_xdata and number == 1000 and _WRITER_STAMP_RX.match(value.strip()):
            continue        # R12 has no DICTIONARYVAR: the stamp is XDATA of the model space block
        digest.update(code + b"=" + value + b"\n")
    close()
    return objects


def _number(value: bytes) -> float | None:
    try:
        return float(value.strip())
    except ValueError:
        return None
