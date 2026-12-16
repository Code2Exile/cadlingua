"""Second-opinion adjudicator — optional LLM review of the DeepL output.

DeepL translates; an LLM ADJUDICATES fidelity (advisory-only, never auto-edits a tolerance).
An LLM (Claude) reviews DeepL output for fidelity.

STATUS: skeleton + Mock are complete and tested. The real ClaudeAdjudicator is opt-in (needs an Anthropic
key) and fails LOUD until wired — same discipline as the backend stubs. Cost lever:
filter to Tier-0/1 only, ONE batched call per drawing.

The key comes from the ANTHROPIC_API_KEY environment variable only.
"""

from __future__ import annotations

import json
from typing import Any, Protocol

# A label to check: what DeepL produced, plus routing metadata.
#   {"handle": str, "layer": str, "tier": 0|1|2, "source": str, "deepl_output": str}
LabelToCheck = dict[str, Any]
# A verdict: advisory only — the engine/UI decides what to do with it.
#   {"handle": str, "faithful": bool, "severity": "critical"|"warn"|"ok",
#    "issue": str|None, "suggestion": str|None}
Verdict = dict[str, Any]


def filter_adjudicatable(items: list[LabelToCheck]) -> list[LabelToCheck]:
    """Cost lever: only Tier-0 (tolerances/safety/proxy/dimension) and Tier-1 (no-glossary,
    fallback, partial) labels are worth an LLM pass. Tier-2 (glossary-matched, codes) skip."""
    return [it for it in items if it.get("tier") in (0, 1)]


class Adjudicator(Protocol):
    def adjudicate(self, items: list[LabelToCheck], target_lang: str) -> list[Verdict]: ...


# Domain-wrong pairs the Mock recognizes — the error class (REV.->PFARRER, TECHO->SHIP)
# that CSV/structural checks miss. Deterministic so the skeleton is testable without a key.
_MOCK_WRONG = {
    ("techo", "ship"): ("critical", "TECHO mistranslated as SHIP (should be ROOF)", "ROOF"),
    ("plano", "map"): ("warn", "PLANO->MAP; in CAD context should be DRAWING", "DRAWING"),
    ("junta", "meeting"): ("critical", "JUNTA->MEETING; in a mechanical drawing it is a GASKET", "GASKET"),
}


class MockAdjudicator:
    """Offline adjudicator (ENGINE_MOCK / no key). Canned, deterministic verdicts so the
    plumbing — filtering, batching, verdict→flag — is testable without cost or network."""

    def adjudicate(self, items: list[LabelToCheck], target_lang: str) -> list[Verdict]:
        out: list[Verdict] = []
        for it in items:
            key = (str(it.get("source", "")).strip().lower(),
                   str(it.get("deepl_output", "")).strip().lower())
            if key in _MOCK_WRONG:
                sev, issue, sugg = _MOCK_WRONG[key]
                out.append({"handle": it.get("handle"), "faithful": False,
                            "severity": sev, "issue": issue, "suggestion": sugg})
            else:
                out.append({"handle": it.get("handle"), "faithful": True,
                            "severity": "ok", "issue": None, "suggestion": None})
        return out


# JSON-schema for structured output (json_schema root must be an object → wrap the array).
_VERDICT_SCHEMA = {
    "type": "object",
    "properties": {
        "verdicts": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "handle": {"type": "string"},
                    "faithful": {"type": "boolean"},
                    "severity": {"type": "string", "enum": ["critical", "warn", "ok"]},
                    "issue": {"type": ["string", "null"]},
                    "suggestion": {"type": ["string", "null"]},
                },
                "required": ["handle", "faithful", "severity", "issue", "suggestion"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["verdicts"],
    "additionalProperties": False,
}

_ADJ_PROMPT = (
    "You are a technical reviewer of engineering-drawing label translations into {target}. "
    "For EACH label decide if the translation is FAITHFUL and domain-correct. PRIORITIZE "
    "tolerances, units, dimensions, materials and safety text — a wrong character there scraps "
    "a part or creates liability. A fluent but domain-wrong translation (e.g. TECHO->SHIP "
    "instead of ROOF) is NOT faithful. severity=critical only when a tolerance/unit/dimension/"
    "safety instruction changed meaning; warn for other domain errors; ok if faithful. Do NOT "
    "rewrite the drawing — only flag and suggest.\nLabels:\n{items}"
)


# Default reviewer model; override per call (`model=`) or with CADLINGUA_REVIEW_MODEL.
DEFAULT_REVIEW_MODEL = "claude-opus-4-8"


class ClaudeAdjudicator:
    """Real adjudicator — one batched structured-output Claude call per drawing.

    Implemented + unit-testable via an injected `client` (no live key needed). Running it LIVE
    is gated only by provisioning a key. Model: the `model` argument, else the
    CADLINGUA_REVIEW_MODEL env var, else DEFAULT_REVIEW_MODEL (a strong model for Tier-0
    tolerance/safety fidelity; a smaller model is fine for bulk Tier-1 fluency).
    Key from the ANTHROPIC_API_KEY env var, never hardcoded.
    """

    def __init__(self, model: str | None = None, api_key: str | None = None,
                 client: Any = None, max_tokens: int = 4096):
        import os
        self.model = model or os.environ.get("CADLINGUA_REVIEW_MODEL") or DEFAULT_REVIEW_MODEL
        self.api_key = api_key
        self.max_tokens = max_tokens
        self._client = client

    def _get_client(self) -> Any:
        if self._client is not None:
            return self._client
        import os
        try:
            import anthropic
        except Exception as e:  # pragma: no cover - depends on env
            raise RuntimeError(
                "anthropic SDK not installed. `pip install anthropic`. (Live use needs an "
                "Anthropic key; pass an injected client for offline tests.)"
            ) from e
        return anthropic.Anthropic(api_key=self.api_key or os.environ.get("ANTHROPIC_API_KEY"))

    def adjudicate(self, items: list[LabelToCheck], target_lang: str) -> list[Verdict]:
        client = self._get_client()
        rendered = "\n".join(
            f"- handle={it.get('handle')} layer={it.get('layer')} tier={it.get('tier')} "
            f"source={it.get('source')!r} deepl={it.get('deepl_output')!r}"
            for it in items
        )
        resp = client.messages.create(
            model=self.model,
            max_tokens=self.max_tokens,
            output_config={"format": {"type": "json_schema", "schema": _VERDICT_SCHEMA}},
            messages=[{"role": "user",
                       "content": _ADJ_PROMPT.format(target=target_lang, items=rendered)}],
        )
        text = next((b.text for b in resp.content if getattr(b, "type", None) == "text"), None)
        if text is None:  # tolerate mocks whose block omits .type
            text = resp.content[0].text
        return list(json.loads(text).get("verdicts", []))


def batch_adjudicate(
    items: list[LabelToCheck],
    adjudicator: Adjudicator | None = None,
    *,
    target_lang: str = "DE",
) -> list[Verdict]:
    """Advisory second-opinion over a drawing's labels.

    Filters to Tier-0/1 (cost), runs ONE adjudicator call, returns verdicts. NEVER mutates
    `items` — the translation is not touched; the UI/reviewer acts on the verdicts.
    Defaults to MockAdjudicator so it runs offline.
    """
    adjudicator = adjudicator or MockAdjudicator()
    scope = filter_adjudicatable(items)
    if not scope:
        return []
    return adjudicator.adjudicate(scope, target_lang)


def verdict_to_flag(verdict: Verdict, item: LabelToCheck) -> dict[str, Any] | None:
    """Map an unfaithful verdict to a telemetry flag. faithful verdicts -> None.

    severity critical -> Tier 0 (RED), warn -> Tier 1 (AMBER). mode "ADJ" = adjudicator-flagged.
    `text_excerpt` must not contain confidential data before leaving the engine.
    """
    if verdict.get("faithful", True):
        return None
    tier = 0 if verdict.get("severity") == "critical" else 1
    return {
        "tier": tier,
        "mode": "ADJ",
        "entity_handle": verdict.get("handle"),
        "layer": item.get("layer"),
        "text_excerpt": (item.get("deepl_output") or "")[:80],
        "issue": verdict.get("issue"),
        "suggestion": verdict.get("suggestion"),
    }
