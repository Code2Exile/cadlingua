"""The dimensions of a drawing as data: a kind, a value, a unit and a tolerance (for `cadlingua-log`).

`written_sizes` reads what a label states ("4x Ø12 H7", "M8x1.25", "R5", "1:20"); nothing is measured.
`measured` reads a DIMENSION entity: the value comes from the geometry, and `agrees` says whether the
number written on the drawing is that value (null: it could not be compared).
"""
from __future__ import annotations

import re
from typing import Any

from .mtext import mtext_plain

_KINDS = {0: "linear", 1: "aligned", 2: "angular", 3: "diameter", 4: "radius", 5: "angular", 6: "ordinate"}
_SYMBOLS = {"%%c": "Ø", "%%d": "°", "%%p": "±", "∅": "Ø", "⌀": "Ø", "ø": "Ø", "φ": "Ø", "º": "°"}
_SYMBOL_RX = re.compile("|".join(map(re.escape, _SYMBOLS)), re.IGNORECASE)
_UNICODE_RX = re.compile(r"\\U\+([0-9A-Fa-f]{4})")

_N = r"\d+(?:[.,]\d+)*"
_NUMBER_RX = re.compile(_N)
_TOLERANCE = rf"(?:\s*±\s*(?P<{{0}}pm>{_N})|\s*\+(?P<{{0}}up>{_N})\s*/?\s*-(?P<{{0}}low>{_N}))"
_UNIT = r"(?:mm|cm|m|in)(?![A-Za-z0-9²³/])"
_FIT = r"(?:[A-Z]{1,2}\d{1,2}(?:/[a-z]{1,2}\d{1,2})?|[a-z]{1,2}\d{1,2})(?![A-Za-z0-9])"


def _sized(name: str, symbol: str) -> str:
    """`symbol` and a number, then optional fit, tolerance and unit."""
    return (rf"{symbol}\s?(?P<{name}>{_N})(?:\s?(?P<{name}_fit>{_FIT}))?"
            rf"{_TOLERANCE.format(name + '_')}?(?:\s?(?P<{name}_unit>{_UNIT}))?")


_SIZE_RX = re.compile(
    r"(?<![A-Za-z0-9.,:/-])(?:(?P<count>\d+)\s?[xX×]\s?)?(?:"
    + _sized("diameter", "Ø")
    + "|" + _sized("radius", "R")
    + rf"|M(?P<thread>{_N})(?:\s?[xX×]\s?(?P<pitch>{_N}))?(?:\s?-?\s?(?P<thread_fit>\d[A-Za-z]\d?[A-Za-z]?))?"
    + rf"|(?P<scale>1:{_N}|{_N}:1)"
    + rf"|(?P<angle>{_N}){_TOLERANCE.format('angle_')}?\s?°(?!\s?[CF])"
    + rf"|(?P<length>{_N})(?:{_TOLERANCE.format('length_')}(?:\s?(?P<length_unit>{_UNIT}))?|\s?(?P<length_unit2>{_UNIT}))"
    + r")(?![A-Za-z0-9:/-]|[.,]\d)")


def readable(text: str) -> str:
    text = _UNICODE_RX.sub(lambda m: chr(int(m.group(1), 16)), text)
    return _SYMBOL_RX.sub(lambda m: _SYMBOLS[m.group(0).lower()], text).strip()


def _number(written: str) -> float:
    """'3605,55' and '3605.55' alike; with several separators, the last one is the decimal one."""
    whole, _, decimals = written.replace(",", ".").rpartition(".")
    return float(f"{whole.replace('.', '')}.{decimals}") if whole else float(decimals)


def _clean(value: float) -> float:
    return round(float(value), 6)


def written_sizes(text: str) -> list[dict[str, Any]]:
    """The sizes a label states, in order. A bare number is not one."""
    sizes = []
    text = readable(text)
    for match in _SIZE_RX.finditer(text):
        found = {key: value for key, value in match.groupdict().items() if value is not None}
        kind = next(k for k in ("diameter", "radius", "thread", "scale", "angle", "length") if k in found)
        if kind == "thread" and found[kind] in "23" and re.search(r"\d\s?$", text[:match.start()]):
            continue                            # "25 M2" is an area
        size: dict[str, Any] = {"kind": "angular" if kind == "angle" else kind}
        if kind == "scale":
            above, below = found[kind].split(":")
            size["value"] = _clean(_number(above) / (_number(below) or 1))
        else:
            size["value"] = _number(found[kind])
        unit = found.get(f"{kind}_unit") or found.get("length_unit2")
        if kind == "angle" or unit:
            size["unit"] = "deg" if kind == "angle" else unit
        if "pitch" in found:
            size["pitch"] = _number(found["pitch"])
        if "count" in found:
            size["count"] = int(found["count"])
        if f"{kind}_fit" in found:
            size["fit"] = found[f"{kind}_fit"]
        both = found.get(f"{kind}_pm")
        if both or f"{kind}_up" in found:
            size["tolerance"] = [-_number(both or found[f"{kind}_low"]), _number(both or found[f"{kind}_up"])]
        sizes.append(size)
    return sizes


def _measurement(entity, kind: str) -> float | None:
    try:
        if entity.dxftype() == "DIMENSION":
            value = entity.get_measurement()
            if kind == "ordinate":
                value = value.x if entity.dxf.dimtype & 64 else value.y
            return abs(_clean(value))
    except Exception:
        pass            # incomplete geometry: fall back to what the CAD program stored
    stored = entity.dxf.get("actual_measurement", None)
    if stored is None or stored < 0:
        return None
    return _clean(stored * 57.29577951308232 if kind == "angular" else stored)


def _shown(entity) -> str | None:
    """The text a reader sees: the override, or what the render block draws."""
    override = (entity.dxf.get("text", "") or "")
    if override and "<>" not in override:
        return readable(mtext_plain(override)) or None     # " " hides the text
    try:
        block = entity.get_geometry_block()
    except Exception:
        block = None
    texts = [mtext_plain(e.text) if e.dxftype() == "MTEXT" else e.dxf.text
             for e in block or () if e.dxftype() in ("TEXT", "MTEXT")]
    return readable(" ".join(texts)) or None


def _agrees(shown: str | None, expected: float | None, step: float) -> bool | None:
    """Is the number written the value, as rounded there? None if there is not exactly one number."""
    numbers = _NUMBER_RX.findall(shown or "")
    if expected is None or len(numbers) != 1:
        return None
    written = numbers[0]
    decimals = len(re.split("[.,]", written)[-1]) if re.search("[.,]", written) else 0
    readings = [(_number(written), decimals)]
    if decimals == 3:
        readings.append((float(re.sub("[.,]", "", written)), 0))     # 1.234 may be 1234
    return any(abs(value - expected) <= max(0.5 * 10 ** -places, step / 2) * 1.001 + 1e-6
               for value, places in readings)


def measured(entity, unit: str | None) -> dict[str, Any]:
    etype = entity.dxftype()
    kind = {"ARC_DIMENSION": "arc_length", "LARGE_RADIAL_DIMENSION": "radius"}.get(
        etype) or _KINDS.get(entity.dimtype, "unknown")
    value = _measurement(entity, kind)
    try:
        style = entity.override()
        get = lambda name, default: style.get(name, default) or default     # noqa: E731
        factor, step = get("dimlfac", 1.0), get("dimrnd", 0.0)
        limits = [-get("dimtm", 0.0), get("dimtp", 0.0)] if get("dimtol", 0) or get("dimlim", 0) else None
        decimal = get("dimlunit", 2) == 2
    except Exception:
        factor, step, limits, decimal = 1.0, 0.0, None, False       # unknown style: nothing to compare with
    angular = kind == "angular"
    shown = _shown(entity)
    # A negative factor applies in paper space only: which one it is here is not known.
    comparable = angular or (decimal and factor > 0)
    expected = value if angular or value is None else value * factor
    record = {"kind": kind, "value": value,
              "unit": "deg" if angular else unit, "text": shown,
              "agrees": _agrees(shown, expected, step) if comparable else None}
    if (entity.dxf.get("text", "") or "") not in ("", "<>"):
        record["override"] = entity.dxf.text
    if not angular and factor != 1:
        record["scale_factor"] = factor
    if limits and any(limits):
        record["tolerance"] = limits
    return record
