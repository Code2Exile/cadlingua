"""Trust telemetry + shaping (tiers/completeness/safety).

NON-INVASIVE: scans the DXF document; does NOT touch the engine hot path (so it can't
regress the translation pipeline). Surfaces what the engine historically swallowed in
silence:

  - failed_count             : per-entity translation failures (read from engine result)
  - proxy_entity_count       : ACAD_PROXY_ENTITY/OBJECT — ezdxf renders but can't expose
                               their text → invisible to the engine
  - proxy_layers             : which layers carry proxy entities
  - anonymous_block_text_count : TEXT/MTEXT/ATTDEF inside '*'-prefixed blocks (not `*U`) the engine
                               skips silently (*D, *T, other *X), EXCLUDING layout blocks and the `*U` blocks it translates
  - gdt_lossy_count          : MTEXT \\S stack-fractions (GD&T) — lossy by design
  - glossary_active          : whether a glossary was available for the run

Shaping layer below: Tier-0/1/2 classification and the completeness formula
(`classify_tier`, `completeness`, `is_safety_text`).
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import ezdxf

_PROXY_TYPES = {"ACAD_PROXY_ENTITY", "ACAD_PROXY_OBJECT"}
# Stack fractions take a divisor char ^ (center), / (fraction) or # (diagonal):
# \S<num>^<den>; , \S<num>/<den>; , \S<num>#<den>;  — match all three (fix:
# the ^-only pattern missed / and # forms).
_GDT_STACK_RX = re.compile(r"\\S[^;]*[\^/#][^;]*;")


def _is_layout_block(name: str | None) -> bool:
    """`doc.blocks` also contains the reserved layout blocks (*Model_Space, *Paper_Space*).
    Those are NOT lost text (the engine processes them via layouts) — exclude them so the
    anon-block tally reflects only *D/*T/*U content blocks (fix: they were over-counted)."""
    low = (name or "").lower()
    return low.startswith("*model_space") or low.startswith("*paper_space")


def is_translated_anonymous_block(name: str | None) -> bool:
    """Anonymous `*U` content blocks: the engine translates their text, so it is not a gap.

    Every other anonymous block stays a gap on purpose. `*T` (AutoCAD table) and `*D`
    (dimension) blocks are only a render cache: AutoCAD rebuilds them from the ACAD_TABLE cells
    and the DIMENSION override, which ezdxf cannot edit reliably, so translating the cache alone
    would be lost on the next edit. Shared by the engine and the scan so they never disagree.
    """
    return (name or "").lower().startswith("*u")


def _iter_block_texts(block) -> int:
    n = 0
    for e in block:
        t = e.dxftype()
        if t == "MTEXT" or t in ("TEXT", "ATTRIB", "ATTDEF"):
            n += 1
    return n


def scan_doc(doc_or_path: Any) -> dict:
    """Walk a DXF doc (or path) and count the silent-failure-mode signals."""
    doc = doc_or_path
    if isinstance(doc_or_path, (str, Path)):
        doc = ezdxf.readfile(str(doc_or_path))

    proxy_count = 0
    proxy_layers: set[str] = set()
    try:
        for entity in doc.entitydb.values():
            if entity.dxftype() in _PROXY_TYPES:
                proxy_count += 1
                layer = getattr(entity.dxf, "layer", None)
                if layer:
                    proxy_layers.add(str(layer))
    except Exception:
        pass

    anon_text = 0
    gdt_lossy = 0
    # Iterate doc.blocks ONCE: in ezdxf the model/paper spaces ARE blocks here, so this
    # visits every entity exactly once (no double-count) and covers blocks + all layouts.
    for block in doc.blocks:
        name = getattr(block, "name", "") or ""
        if name.startswith("*") and not _is_layout_block(name)                 and not is_translated_anonymous_block(name):
            anon_text += _iter_block_texts(block)
        for e in block:
            if e.dxftype() == "MTEXT":
                gdt_lossy += len(_GDT_STACK_RX.findall(e.text or ""))

    return {
        "proxy_entity_count": proxy_count,
        "proxy_layers": sorted(proxy_layers),
        "anonymous_block_text_count": anon_text,
        "gdt_lossy_count": gdt_lossy,
    }


# --- shaping: tiers, completeness, safety-text -----------------------------

_TIER0_MODES = frozenset({"A", "C", "H", "I", "SAFETY"})
_TIER1_MODES = frozenset({"D", "E", "F", "J"})


def classify_tier(mode: str) -> int:
    """0=RED (do-not-trust w/o review) · 1=AMBER (review recommended) · 2=GREEN.
    A proxy · C anon-block · H GD&T · I dimension · SAFETY → 0. D no-glossary · E overflow ·
    F mixed-lang · J partial-outage → 1."""
    if mode in _TIER0_MODES:
        return 0
    if mode in _TIER1_MODES:
        return 1
    return 2


def completeness(translated_count: int, failed_count: int,
                 proxy_entity_count: int, anonymous_block_text_count: int) -> float:
    """translated / (translated + failed + proxy + anon). `skipped` is intentionally NOT in
    the denominator — skips are mostly correct preservation of cotas/codes; counting them as
    incompleteness would lie. Returns 1.0 when nothing was translatable."""
    denom = translated_count + failed_count + proxy_entity_count + anonymous_block_text_count
    if denom <= 0:
        return 1.0
    return round(translated_count / denom, 4)


_SAFETY_WORDS = frozenset({
    "peligro", "peligroso", "atencion", "atención", "cuidado", "advertencia", "riesgo",
    "prohibido", "obligatorio", "tension", "tensión", "inflamable", "toxico", "tóxico",
    "seguridad", "danger", "dangerous", "warning", "caution", "hazard", "hazardous",
    "forbidden", "flammable", "toxic", "voltage", "gefahr", "achtung", "vorsicht",
    "warnung", "verboten", "spannung", "entflammbar", "sicherheit", "giftig",
})
_SAFETY_PHRASES = (
    "alta tension", "alta tensión", "high voltage", "do not", "no pasar", "no tocar",
    "no entrar", "keep out", "nicht offnen", "nicht öffnen", "hochspannung",
    "riesgo electrico", "riesgo eléctrico",
)
_WORD_RX = re.compile(r"[a-záéíóúüñäöß]+", re.IGNORECASE)


def is_safety_text(text: str | None) -> bool:
    """Tier-0 capture net for safety/operating-instruction text. Bias: over-marking safety is
    the cheap error; under-marking is the expensive one. Extend via engine `safety_lexicon`."""
    if not text:
        return False
    norm = text.lower()
    if _SAFETY_WORDS & set(_WORD_RX.findall(norm)):
        return True
    return any(p in norm for p in _SAFETY_PHRASES)


def build_telemetry(engine_result: dict, input_doc_or_path: Any) -> dict:
    """Combine the engine's own counters (translated/skipped/failed/glossary_active) with a
    non-invasive scan, then add the shaping (completeness + any_silent_risk). Flat dict."""
    scan = scan_doc(input_doc_or_path)
    out = {
        "translated_count": int(engine_result.get("translated_count", 0)),
        "skipped_count": int(engine_result.get("skipped_count", 0)),
        "failed_count": int(engine_result.get("failed_count", 0)),
        "glossary_active": bool(engine_result.get("glossary_active", False)),
    }
    out.update(scan)
    out["completeness"] = completeness(
        out["translated_count"], out["failed_count"],
        out["proxy_entity_count"], out["anonymous_block_text_count"],
    )
    out["any_silent_risk"] = bool(
        out["failed_count"] or out["proxy_entity_count"]
        or out["anonymous_block_text_count"] or out["gdt_lossy_count"]
    )
    return out


if __name__ == "__main__":
    import json
    import sys
    print(json.dumps(scan_doc(sys.argv[1]), indent=2, ensure_ascii=False))
