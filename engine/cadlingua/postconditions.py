"""Postconditions checked before a translated drawing is delivered.

The engine says what it did (the manifest records). This module measures what actually changed,
from two walks of the document it did not write (`Inventory` before and after) and from the saved
file read back from disk, and compares the three:

  inventory_complete     every label has a record with a valid state; nothing appeared or vanished;
                         a label the records call preserved, unsupported or failed is byte-identical
  protected_tokens       numbers, codes, units, tolerances and `<>` are the same multiset in every
                         label before and after
  placeholders_restored  no `<x id="0"/>` protection tag and no new XML escape is left in a label
  geometry_by_handle     every entity keeps its handle, type and all DXF tags except the label text
                         (an MTEXT may change height/width only where the record declares it)
  saved_file_matches     the file on disk holds exactly the final text of every record

All five are critical: if one fails the drawing is not delivered as good (`DeliveryRejected`),
and the manifest lists the violations with the handle of each.

`label_problem` is the same token check for ONE label. The engine calls it on each translator
answer, so an answer that changes a number costs that one label (kept as it was, state `failed`)
instead of the whole drawing. The checks here run afterwards on everything, whatever the engine
believed.
"""
from __future__ import annotations

import re
from collections import Counter
from typing import Any, Iterable

from .manifest import NEEDS_REVIEW, STATES, TRANSLATED

# A number glued or next to a unit. The engine protects these from the translator with XML
# placeholders (it is `DWGDXFTranslator.PROTECTED_TOKEN_RX`), so they must come back verbatim.
UNIT_TOKEN_RX = re.compile(
    r"(?<![A-Za-z0-9])("
    r"\d+(?:[.,]\d+)?\s*(?:m3/h|m³/h|m2|m²|m3|min|mm\.w\.c\.|mm|cm|bar|kW|MW|kW/h|kg/h|kg|°C|degC|%)"
    r"|m3/h|m³/h|m2|m²|mm\.w\.c\."
    r")(?![A-Za-z0-9])",
    re.IGNORECASE,
)
# Unit symbols the placeholder regex above does not cover, written as their standards write
# them. Matching is case-sensitive on purpose: after a number, "in" is an inch and "A" an ampere,
# but "DE", "EN", "Y" (1 DE 2, 3 Y 4) are words a translation must be free to change. A
# one-letter symbol does not count when another number follows it ("3 A 5" is "3 to 5").
_SHORT_UNITS = (
    "mm cm dm m km µm um nm in ft yd "
    "mg g kg t lb oz "
    "N kN MN daN Nm Pa hPa kPa MPa GPa bar mbar psi "
    "mV V kV mA A kA W kW MW VA kVA Ω ohm µF "
    "Hz kHz MHz rpm ms s min h "
    "ml cl dl l L "
    "K °C °F ° J kJ dB lm lx "
    "MM CM KM KG BAR MBAR PSI KW KV MPA KPA HZ RPM ML"
).split()
_SHORT_UNIT_RX = re.compile(
    r"(?<![A-Za-z0-9.,])(\d+(?:[.,]\d+)?)\s?("
    + "|".join(sorted((re.escape(unit) for unit in _SHORT_UNITS), key=len, reverse=True))
    + r")(?![A-Za-z0-9°])"
)
_NUMBER_RX = re.compile(r"\d+(?:[.,]\d+)*")
_RUN_SPLIT_RX = re.compile(r"[\s\[\](){}\"'«»“”]+")
_PLACEHOLDER_RX = re.compile(r"<x\s+id=|</x>", re.IGNORECASE)
_XML_ESCAPES = ("&amp;", "&lt;", "&gt;")
_EDGE_PUNCTUATION = ".,;:!?"

MAX_VIOLATIONS_LISTED = 50
MIN_HEIGHT_RATIO = 0.65     # the engine never shrinks an MTEXT below 65 % of its height

CHECKS = ("inventory_complete", "protected_tokens", "placeholders_restored",
          "geometry_by_handle", "saved_file_matches")


class DeliveryRejected(Exception):
    """A critical postcondition failed: the translated drawing was not delivered."""

    def __init__(self, message: str, manifest: dict | None = None) -> None:
        super().__init__(message)
        self.manifest = manifest


def protected_tokens(visible: str | None) -> Counter:
    """Multiset of what a translation must carry over verbatim from a label's visible text.

      ("number", "3605,55")  every run of digits, with its decimals
      ("code", "H7/h6")      every space-separated run that has a digit and anything else:
                             codes (DEMO-001-A), sizes (Ø12, M8x1.25), scales (1:50),
                             tolerances (+0.1/-0.1, ±0,05)
      ("unit", "5mm")        a number with its unit, spaces removed: the units the engine shields
                             from the translator, and short symbols written as their standards
                             write them (5 in, 24 V, 40 Nm, 3 kN)
      ("measure", "<>")      the dimension-measurement placeholder
    """
    text = visible or ""
    tokens: Counter = Counter()
    for match in _NUMBER_RX.finditer(text):
        tokens[("number", match.group(0))] += 1
    for run in _RUN_SPLIT_RX.split(text.replace("<>", " ")):
        run = run.strip(_EDGE_PUNCTUATION)
        if any(ch.isdigit() for ch in run) and not _NUMBER_RX.fullmatch(run):
            tokens[("code", run)] += 1
    covered = []
    for match in UNIT_TOKEN_RX.finditer(text):
        tokens[("unit", re.sub(r"\s+", "", match.group(0)))] += 1
        covered.append(match.span())
    for match in _SHORT_UNIT_RX.finditer(text):
        unit = match.group(2)
        if any(start < match.end() and match.start() < end for start, end in covered):
            continue                    # already counted by the placeholder regex
        if len(unit) == 1 and re.match(r"\s?\d", text[match.end():]):
            continue                    # "3 A 5": a connector between two numbers, not a unit
        tokens[("unit", match.group(1) + unit)] += 1
    measure = text.count("<>")
    if measure:
        tokens[("measure", "<>")] = measure
    return tokens


def _token_diff(before: Counter, after: Counter) -> str:
    lost = sorted(f"{kind} {value!r}" for (kind, value), n in (before - after).items() for _ in range(n))
    added = sorted(f"{kind} {value!r}" for (kind, value), n in (after - before).items() for _ in range(n))
    parts = []
    if lost:
        parts.append("lost " + ", ".join(lost[:6]))
    if added:
        parts.append("added " + ", ".join(added[:6]))
    return "; ".join(parts)


def _placeholder_problem(before_raw: str, after_raw: str) -> str | None:
    if _PLACEHOLDER_RX.search(after_raw) and not _PLACEHOLDER_RX.search(before_raw):
        return "a protection tag <x .../> was left in the text"
    for escape in _XML_ESCAPES:
        if after_raw.count(escape) > before_raw.count(escape):
            return f"an XML escape {escape} was left in the text"
    return None


def label_problem(before_visible: str, after_visible: str,
                  before_raw: str, after_raw: str) -> tuple[str, str] | None:
    """(reason, detail) if a translator answer must not be written for this label, else None."""
    if not (after_visible or "").strip():
        return "empty_translation", "the translator returned no text"
    placeholder = _placeholder_problem(before_raw or "", after_raw or "")
    if placeholder:
        return "placeholder_not_restored", placeholder
    before, after = protected_tokens(before_visible), protected_tokens(after_visible)
    if before != after:
        return "protected_token_changed", _token_diff(before, after)
    return None


class _Report:
    def __init__(self) -> None:
        self.violations: list[dict[str, Any]] = []
        self.counts = {check: 0 for check in CHECKS}
        self.warnings: list[str] = []
        self.unverified = 0        # entities whose data could not be fingerprinted, so not compared

    def add(self, check: str, detail: str, key: tuple[str, str] | None = None,
            handle: str | None = None) -> None:
        self.counts[check] += 1
        if len(self.violations) < MAX_VIOLATIONS_LISTED:
            entry: dict[str, Any] = {"check": check, "detail": detail}
            if key is not None:
                entry["handle"], entry["field"] = key
            elif handle is not None:
                entry["handle"] = handle
            self.violations.append(entry)

    def to_json(self, ran: Iterable[str]) -> dict[str, Any]:
        ran = list(ran)
        total = sum(self.counts.values())
        # "passed" means every entity was compared. If some could not be fingerprinted the
        # checks found nothing wrong in what they saw, but they did not see everything.
        status = "failed" if total else ("passed_unverified" if self.unverified else "passed")
        return {
            "status": status,
            "unverified_entities": self.unverified,
            "checks": [{"id": check, "critical": True, "passed": self.counts[check] == 0,
                        "violations": self.counts[check]} for check in ran],
            "violations_total": total,
            "violations": self.violations,
            "warnings": self.warnings,
        }


def validate(before, before_texts: dict, after, after_texts: dict, records: list,
             saved=None, baseline_objects: dict | None = None, saved_objects: dict | None = None,
             raw_error: str | None = None) -> dict[str, Any]:
    """Run the postconditions.

    before        Inventory(doc, signatures=True) taken before the engine wrote anything
    before_texts  before.texts() captured at that moment (the slots read live entities)
    after         Inventory(doc, signatures=True) of the same document after the engine
    after_texts   after.texts() captured before the document is saved
    records       the engine's LabelRecord list (its claim)
    saved         Inventory of the saved file read back from disk, or None to skip that check
    baseline_objects, saved_objects
                  dxf_raw.raw_fingerprints of the drawing saved unchanged and of the translated
                  file: every object of the saved file is compared with the baseline by handle
    raw_error     why those two could not be read (the result is then `passed_unverified`)
    """
    report = _Report()
    kinds = {slot.key: slot for slot in before.slots}
    kinds.update({slot.key: slot for slot in after.slots if slot.key not in kinds})

    # -- inventory_complete ----------------------------------------------------------------
    by_key: dict[tuple[str, str], Any] = {}
    for record in records:
        if record.key in by_key:
            report.add("inventory_complete", "two records for the same label", record.key)
        by_key[record.key] = record
        if record.state not in STATES or not record.reason:
            report.add("inventory_complete", f"record without a valid state ({record.state!r})", record.key)
    for key in before_texts.keys() - after_texts.keys():
        report.add("inventory_complete", f"label vanished: {before_texts[key]!r}", key)
    for key in after_texts.keys() - before_texts.keys():
        report.add("inventory_complete", f"label appeared: {after_texts[key]!r}", key)
    for key in before_texts.keys() - by_key.keys():
        report.add("inventory_complete", f"label without a record: {before_texts[key]!r}", key)
    for key in by_key.keys() - before_texts.keys():
        report.add("inventory_complete", "record for a label that is not in the drawing", key)
    for key, record in by_key.items():
        if key not in before_texts or key not in after_texts:
            continue
        was, now = before_texts[key], after_texts[key]
        if record.original != was:
            report.add("inventory_complete",
                       f"record says the original was {record.original!r}, the drawing had {was!r}", key)
        if record.final != now:
            report.add("inventory_complete",
                       f"record says the final text is {record.final!r}, the drawing has {now!r}", key)
        if was != now and (record.action != "translated"
                           or record.state not in (TRANSLATED, NEEDS_REVIEW)):
            report.add("inventory_complete",
                       f"label marked {record.state} ({record.reason}) was changed: {was!r} -> {now!r}", key)

    # -- protected_tokens / placeholders_restored ------------------------------------------
    for key in before_texts.keys() & after_texts.keys():
        was, now = before_texts[key], after_texts[key]
        if was == now or was is None or now is None:
            continue
        slot = kinds[key]
        tokens_before = protected_tokens(slot.visible(was))
        tokens_after = protected_tokens(slot.visible(now))
        if tokens_before != tokens_after:
            report.add("protected_tokens",
                       f"{_token_diff(tokens_before, tokens_after)} in {was!r} -> {now!r}", key)
        placeholder = _placeholder_problem(was, now)
        if placeholder:
            report.add("placeholders_restored", f"{placeholder}: {now!r}", key)

    # -- geometry_by_handle ----------------------------------------------------------------
    sig_before, sig_after = before.signatures or {}, after.signatures or {}
    declared = {record.handle: record.adjustments for record in records if record.adjustments}
    for handle in sig_before.keys() - sig_after.keys():
        report.add("geometry_by_handle", f"entity removed ({sig_before[handle][0]})", handle=handle)
    for handle in sig_after.keys() - sig_before.keys():
        report.add("geometry_by_handle", f"entity added ({sig_after[handle][0]})", handle=handle)
    for handle in sig_before.keys() & sig_after.keys():
        type_before, digest_before, extra_before = sig_before[handle]
        type_after, digest_after, extra_after = sig_after[handle]
        if type_before != type_after:
            report.add("geometry_by_handle", f"entity type changed {type_before} -> {type_after}", handle=handle)
        elif digest_before != digest_after:
            report.add("geometry_by_handle",
                       f"{type_before}: data other than the label text changed", handle=handle)
        elif extra_before != extra_after:
            problem = _undeclared_adjustment(extra_before, extra_after, declared.get(handle))
            if problem:
                report.add("geometry_by_handle", f"{type_before}: {problem}", handle=handle)
    if before.block_names != after.block_names:
        report.add("geometry_by_handle", "the set of blocks changed")
    if before.unsigned_count or after.unsigned_count:
        report.unverified = max(before.unsigned_count, after.unsigned_count)
        report.warnings.append(
            f"{max(before.unsigned_count, after.unsigned_count)} entities could not be fingerprinted; "
            "their geometry was not compared")

    ran = [check for check in CHECKS if check != "saved_file_matches"]
    # -- saved_file_matches ----------------------------------------------------------------
    if saved is not None:
        ran.append("saved_file_matches")
        saved_texts = saved.texts()
        holders = [(slot.key, slot.container, slot.entity_type, slot.field) for slot in after.slots]
        read_back = [(slot.key, slot.container, slot.entity_type, slot.field) for slot in saved.slots]
        if (after_texts.keys() != saved_texts.keys()
                and [h[1:] for h in holders] == [h[1:] for h in read_back]):
            # A DXF R12 may be written without handles, and the ones ezdxf gives the entities when
            # it reads the file back are then not the ones they had in memory. The labels are the
            # same holders in the same order: pair them by position.
            saved_texts = {mine[0]: saved_texts[theirs[0]] for mine, theirs in zip(holders, read_back)}
            report.warnings.append("the file does not keep handles: its labels were compared by position")
        for key in after_texts.keys() - saved_texts.keys():
            report.add("saved_file_matches", f"label missing in the saved file: {after_texts[key]!r}", key)
        for key in saved_texts.keys() - after_texts.keys():
            report.add("saved_file_matches", f"label only in the saved file: {saved_texts[key]!r}", key)
        for key in after_texts.keys() & saved_texts.keys():
            # A DXF older than R2007 has a code page: ezdxf writes a character outside it as
            # backslash-U+XXXX and reads it back that way. It is the same text.
            if _decode_code_points(after_texts[key]) != _decode_code_points(saved_texts[key]):
                report.add("saved_file_matches",
                           f"the saved file has {saved_texts[key]!r}, expected {after_texts[key]!r}", key)
        if saved.entity_count != after.entity_count:
            report.add("saved_file_matches",
                       f"the saved file has {saved.entity_count} entities, expected {after.entity_count}")
        if saved.block_names != after.block_names:
            report.add("saved_file_matches", "the saved file has a different set of blocks")
        if baseline_objects is not None and saved_objects is not None:
            _compare_saved_objects(report, baseline_objects, saved_objects, records)
        elif raw_error:
            report.unverified += 1
            report.warnings.append(
                f"the saved file could not be compared object by object ({raw_error})")
    return report.to_json(ran)


def _compare_saved_objects(report: _Report, baseline: dict, saved: dict, records: list) -> None:
    """Every object of the saved file against the drawing saved unchanged, by handle: tables,
    blocks, entities and objects, all their tags except label text. An MTEXT may differ in its
    height and width only as its record declares."""
    declared = {record.handle: record.adjustments for record in records if record.adjustments}
    for handle in baseline.keys() - saved.keys():
        report.add("saved_file_matches", f"{baseline[handle][0]} missing in the saved file", handle=handle)
    for handle in saved.keys() - baseline.keys():
        report.add("saved_file_matches", f"{saved[handle][0]} only in the saved file", handle=handle)
    for handle in baseline.keys() & saved.keys():
        kind_before, digest_before, extra_before = baseline[handle]
        kind_after, digest_after, extra_after = saved[handle]
        if kind_before != kind_after:
            report.add("saved_file_matches",
                       f"object type in the saved file is {kind_after}, was {kind_before}", handle=handle)
        elif digest_before != digest_after:
            report.add("saved_file_matches",
                       f"{kind_before}: the saved file differs from the original in data other "
                       f"than the label text", handle=handle)
        elif extra_before != extra_after:
            claims = declared.get(handle) or {}
            for name, old, new in zip(("char_height", "width"), extra_before, extra_after):
                claim = claims.get(name)
                if not _same_number(old, new) and not (
                        claim and _same_number(claim[0], old) and _same_number(claim[1], new)):
                    report.add("saved_file_matches",
                               f"{kind_before}: {name} in the saved file is {new!r}, was {old!r}, "
                               f"and the record does not declare it", handle=handle)


def _same_number(first, second) -> bool:
    """Equal as written in a DXF file (None and 0 both mean 'not set')."""
    first, second = first or 0.0, second or 0.0
    return abs(first - second) <= 1e-9 * max(1.0, abs(first), abs(second))


_CODE_POINT_RX = re.compile(r"\\U\+([0-9A-Fa-f]{4})")


def _decode_code_points(text: str | None) -> str | None:
    """Text with every backslash-U+XXXX written as the character it stands for."""
    if not text or "\\U+" not in text:
        return text
    return _CODE_POINT_RX.sub(lambda match: chr(int(match.group(1), 16)), text)


def _undeclared_adjustment(before: tuple, after: tuple, declared: dict | None) -> str | None:
    """MTEXT char height / width changed: allowed only as the record declares, and only to fit."""
    names = ("char_height", "width")
    for name, old, new in zip(names, before, after):
        if old == new:
            continue
        claim = (declared or {}).get(name)
        if claim is None or list(claim) != [old, new]:
            return f"{name} changed {old!r} -> {new!r} without the record declaring it"
        if name == "char_height":
            if not (old and new and MIN_HEIGHT_RATIO - 1e-9 <= new / old <= 1.0):
                return f"char_height changed {old!r} -> {new!r}, outside the allowed shrink"
        elif not (new and new > 0):
            return f"width changed {old!r} -> {new!r}, not a positive width"
    return None


def rejection_message(validation: dict[str, Any]) -> str:
    failed = [check["id"] for check in validation.get("checks", []) if not check["passed"]]
    first = (validation.get("violations") or [{}])[0]
    where = f" (entity {first['handle']})" if first.get("handle") else ""
    return (f"Translation rejected by the post-translation checks: "
            f"{validation.get('violations_total', 0)} violation(s) in {', '.join(failed)}. "
            f"First: {first.get('detail', '?')}{where}. The drawing was not delivered.")
