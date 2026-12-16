"""Trust layer — per-file confidence and quality signals.

Scope of THIS package:
  - adjudicator.py : the optional second-opinion reviewer (DeepL→LLM-adjudicate, advisory-only).
  - DISCLAIMERS.md : ready-to-use liability strings (non-warranty, source-controlling, badges).

The telemetry/detection logic is CANONICAL in the engine package
(`engine/cadlingua/telemetry.py`) — the raw counters live there and this layer
contributed the tier/completeness/safety shaping in-place (no duplicate here, per the
no-drift rule). Import telemetry from the engine, not from trust.
"""

from .adjudicator import (
    LabelToCheck,
    Verdict,
    Adjudicator,
    MockAdjudicator,
    ClaudeAdjudicator,
    filter_adjudicatable,
    batch_adjudicate,
    verdict_to_flag,
)

__all__ = [
    "LabelToCheck",
    "Verdict",
    "Adjudicator",
    "MockAdjudicator",
    "ClaudeAdjudicator",
    "filter_adjudicatable",
    "batch_adjudicate",
    "verdict_to_flag",
]
