"""Trust telemetry: the legacy gap counters and the safety-text net.

The counters come from the same single walk the engine translates from
(`cadlingua.inventory.Inventory`), so the report and the engine see one inventory:

  - proxy_entity_count         : ACAD_PROXY_ENTITY/OBJECT, whose text ezdxf cannot expose
  - proxy_layers               : which layers carry proxy entities
  - anonymous_block_text_count : TEXT/MTEXT/ATTDEF inside `*`-prefixed blocks the engine does
                                 not write (`*T`, `*D`, other `*X`), EXCLUDING layout blocks and
                                 the `*U` blocks it translates. An upper bound: it also counts
                                 plain numbers. The manifest says which of them are real text.
  - gdt_lossy_count            : MTEXT \\S stack fractions (GD&T), flattened when translated

They are kept for the summary keys and response headers that existed before the per-label
manifest (`cadlingua.manifest`), which is the report to rely on. There is no completeness
ratio any more: it excluded what was skipped and read 1.0 for an empty drawing.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import ezdxf

from .inventory import Inventory, is_translated_anonymous_block  # noqa: F401  (re-exported)


def scan_doc(doc_or_path: Any) -> dict:
    """Legacy gap counters of a DXF doc (or path), from the shared inventory walk."""
    doc = doc_or_path
    if isinstance(doc_or_path, (str, Path)):
        doc = ezdxf.readfile(str(doc_or_path))
    return Inventory(doc).legacy_counters()


# --- shaping: tiers, safety-text ------------------------------------------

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


if __name__ == "__main__":
    import json
    import sys
    print(json.dumps(scan_doc(sys.argv[1]), indent=2, ensure_ascii=False))
