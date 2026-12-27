"""Per-label manifest: what happened to every label of a drawing.

One record per label, each with exactly one state:

  translated    sent to the translator and written back
  preserved     kept verbatim on purpose (a number, a code, a scale...); `reason` says which rule
  failed        the translator raised, or its answer broke a protected token; the original stays
  unsupported   translatable text the engine cannot write (AutoCAD table or dimension render
                block, proxy entity, multiline attribute...)
  needs_review  written or kept, but a person has to look: text in an anonymous `*U` block,
                short labels kept by a length rule, flattened stacked tolerances, safety text...

There is no percentage. `coverage` is a verdict derived from the counts and is never "complete"
when a label was lost, could not be read or has to be reviewed.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

SCHEMA = "cadlingua.manifest/1"

TRANSLATED = "translated"
PRESERVED = "preserved"
FAILED = "failed"
UNSUPPORTED = "unsupported"
NEEDS_REVIEW = "needs_review"
STATES = (TRANSLATED, PRESERVED, FAILED, UNSUPPORTED, NEEDS_REVIEW)

# Why a kept label is not simply "preserved": a length rule guessed, nobody checked.
REVIEW_WHEN_KEPT = frozenset({
    "two_letter_label",        # NO, SI, UP: may be a word
    "short_uppercase_word",    # EJE, TAPA, PUMP: 3-4 capitals are kept as if they were codes
    "short_label",             # Nº 5, S/N: fewer than 3 letters and not mostly digits
    "cad_escape_with_text",    # %%U TITLE: the whole label is kept because of the escape
    "already_in_target_language",  # one word from the English list and none from the Spanish one:
                                   # "Gas inerte" reads as English to that rule
})

# A kept label that is not preserved on purpose: text the engine cannot handle at all.
UNSUPPORTED_WHEN_KEPT = frozenset({
    "unsupported_script",      # words in Cyrillic, Greek, CJK...: the classifier only knows Latin
})


@dataclass
class LabelRecord:
    handle: str
    container: str
    container_kind: str
    entity_type: str
    field: str
    state: str = ""
    reason: str = ""
    original: str | None = None
    final: str | None = None
    owner_handle: str | None = None
    notes: list[str] = field(default_factory=list)
    safety: bool = False
    adjustments: dict[str, list] | None = None   # MTEXT char_height / width changed to fit
    detail: str | None = None                    # error text, or the rejected translation
    approved: dict[str, str] | None = None       # a person's approval of an earlier run, reused here
    action: str = "none"                         # translated | kept | failed | none (not serialized)

    @property
    def key(self) -> tuple[str, str]:
        return (self.handle, self.field)

    def to_json(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "handle": self.handle,
            "container": self.container,
            "container_kind": self.container_kind,
            "entity_type": self.entity_type,
            "field": self.field,
            "state": self.state,
            "reason": self.reason,
            "original": self.original,
            "final": self.final,
            "changed": self.original != self.final,
        }
        if self.owner_handle:
            out["owner_handle"] = self.owner_handle
        if self.notes:
            out["notes"] = list(self.notes)
        if self.safety:
            out["safety"] = True
        if self.adjustments:
            out["adjustments"] = self.adjustments
        if self.detail:
            out["detail"] = self.detail
        if self.approved:
            out["approved"] = dict(self.approved)
        return out


def count_states(records: Iterable[LabelRecord]) -> dict[str, int]:
    counts = {state: 0 for state in STATES}
    total = 0
    for record in records:
        counts[record.state] = counts.get(record.state, 0) + 1
        total += 1
    counts["total"] = total
    return counts


def count_reasons(records: Iterable[LabelRecord]) -> dict[str, dict[str, int]]:
    out: dict[str, dict[str, int]] = {}
    for record in records:
        by_state = out.setdefault(record.state, {})
        by_state[record.reason] = by_state.get(record.reason, 0) + 1
    return {state: dict(sorted(reasons.items())) for state, reasons in sorted(out.items())}


def coverage(counts: dict[str, int] | None, unreadable: int = 0) -> str:
    """Verdict, never a percentage.

    unknown       no inventory, or entities whose text cannot be read (proxies...)
    incomplete    at least one label failed or is unsupported
    needs_review  nothing lost, but some labels have to be looked at
    no_labels     the drawing has no label text at all
    complete      every label is translated or preserved on purpose
    """
    if counts is None or unreadable > 0:
        return "unknown"
    if counts.get(FAILED, 0) or counts.get(UNSUPPORTED, 0):
        return "incomplete"
    if counts.get(NEEDS_REVIEW, 0):
        return "needs_review"
    if counts.get("total", 0) == 0:
        return "no_labels"
    return "complete"


def sha256_of(path: str | Path) -> str | None:
    try:
        digest = hashlib.sha256()
        with open(path, "rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()
    except OSError:
        return None


def build_manifest(*, records: list[LabelRecord], inventory, input_path, output_path,
                   target_lang: str | None, demo: bool, engine_version: str,
                   validation: dict | None, delivered: bool,
                   delivery: str | None = None, input_sha256: str | None = None) -> dict[str, Any]:
    """`delivery` is "delivered", "rejected" (a check before delivery failed) or "aborted"
    (the translator failed for every label, so nothing was written)."""
    counts = count_states(records)
    unreadable = sum(1 for record in records if record.original is None)
    return {
        "schema": SCHEMA,
        "engine_version": engine_version,
        # the hash taken before the engine wrote anything, when the caller has it
        "input": {"path": str(input_path), "sha256": input_sha256 or sha256_of(input_path)},
        "output": ({"path": str(output_path), "sha256": sha256_of(output_path)}
                   if delivered else None),
        "target_lang": target_lang,
        "demo": bool(demo),
        "delivery": delivery or ("delivered" if delivered else "rejected"),
        "coverage": coverage(counts, unreadable),
        "counts": counts,
        "reasons": count_reasons(records),
        "safety_labels": sum(1 for record in records if record.safety),
        "unreadable_entities": unreadable,
        # Proxy objects that are not drawn (OBJECTS section): data of another application that
        # cannot be read. They are not labels, so they do not change `coverage`; they are named.
        "unreadable_objects": list(getattr(inventory, "unreadable_objects", ())),
        "entities_scanned": inventory.entity_count,
        "empty_text_entities": inventory.empty_text_count,
        "dimensions_without_override": inventory.dimension_without_override_count,
        "validation": validation,
        "labels": [record.to_json() for record in records],
    }


def is_settled(coverage: str | None, validation: str | None) -> bool:
    """The rule of `--require-complete` and of the web app's `require_complete`: every label is
    translated or preserved on purpose, and the checks before delivery compared everything."""
    return coverage in ("complete", "no_labels") and validation == "passed"


def summary_of(manifest: dict[str, Any]) -> dict[str, Any]:
    """The short form for the CLI summary and the API headers: counts, verdict, validation."""
    validation = manifest.get("validation") or {}
    return {
        "labels": dict(manifest["counts"]),
        "coverage": manifest["coverage"],
        "delivery": manifest["delivery"],
        "validation": validation.get("status", "not_run"),
        "unverified_entities": validation.get("unverified_entities", 0),
        "violations": [v.get("check") for v in validation.get("violations", [])],
    }


def write_manifest(path: str | Path, manifest: dict[str, Any]) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(target.name + ".tmp")
    tmp.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(target)
    return target


def keep_approved(path: str | Path) -> Path | None:
    """Before a new run replaces the manifest at `path`: if a person approved labels in it, copy it to
    `<name>.approved-<n>.manifest.json` (first free number) and return the copy."""
    target = Path(path)
    try:
        labels = json.loads(target.read_text(encoding="utf-8"))["labels"]
        if not any("approved" in label for label in labels):
            return None
    except (OSError, ValueError, KeyError, TypeError):
        return None      # no manifest there, or a file that is not one
    stem, n = target.name.removesuffix(".json").removesuffix(".manifest"), 1
    while (copy := target.with_name(f"{stem}.approved-{n}.manifest.json")).exists():
        n += 1
    copy.write_bytes(target.read_bytes())
    return copy


def default_manifest_path(output_path: str | Path) -> Path:
    """<output>.manifest.json next to the translated drawing (drawing_DE.dxf.manifest.json)."""
    output = Path(output_path)
    return output.with_name(output.name + ".manifest.json")
