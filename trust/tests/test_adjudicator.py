"""Tests for the adjudicator skeleton (advisory second-opinion). No pytest needed."""

from __future__ import annotations

import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(os.path.dirname(_HERE))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from trust import adjudicator as adj  # noqa: E402

_failures: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    if cond:
        print(f"  PASS  {name}")
    else:
        print(f"  FAIL  {name}  {detail}")
        _failures.append(name)


def _items():
    return [
        {"handle": "1A", "layer": "TXT", "tier": 0, "source": "TECHO", "deepl_output": "SHIP"},
        {"handle": "1B", "layer": "TXT", "tier": 1, "source": "PLANO", "deepl_output": "MAP"},
        {"handle": "1C", "layer": "TXT", "tier": 0, "source": "BOMBA", "deepl_output": "PUMP"},
        {"handle": "1D", "layer": "COTA", "tier": 2, "source": "Ø12", "deepl_output": "Ø12"},
    ]


def test_filter_scope():
    scope = adj.filter_adjudicatable(_items())
    handles = {i["handle"] for i in scope}
    check("filter keeps tier 0/1", handles == {"1A", "1B", "1C"}, f"got {handles}")
    check("filter drops tier 2", "1D" not in handles)


def test_mock_flags_wrong_passes_right():
    verdicts = {v["handle"]: v for v in adj.MockAdjudicator().adjudicate(_items()[:3], "EN-GB")}
    check("TECHO->SHIP unfaithful", verdicts["1A"]["faithful"] is False)
    check("TECHO->SHIP critical", verdicts["1A"]["severity"] == "critical")
    check("TECHO->SHIP suggests ROOF", verdicts["1A"]["suggestion"] == "ROOF")
    check("PLANO->MAP warn", verdicts["1B"]["severity"] == "warn")
    check("BOMBA->PUMP faithful", verdicts["1C"]["faithful"] is True)


def test_batch_advisory_and_nonmutating():
    items = _items()
    snapshot = [dict(i) for i in items]
    verdicts = adj.batch_adjudicate(items, target_lang="EN-GB")
    # only Tier-0/1 adjudicated (3, not 4)
    check("batch scope 3", len(verdicts) == 3, f"got {len(verdicts)}")
    # inputs untouched (advisory — never mutates the translation)
    check("inputs not mutated", items == snapshot)


def test_batch_empty_scope():
    only_t2 = [{"handle": "X", "layer": "C", "tier": 2, "source": "Ø12", "deepl_output": "Ø12"}]
    check("empty scope -> no calls", adj.batch_adjudicate(only_t2) == [])


def test_verdict_to_flag():
    items = {i["handle"]: i for i in _items()}
    verdicts = {v["handle"]: v for v in adj.MockAdjudicator().adjudicate(_items()[:3], "EN-GB")}
    f_crit = adj.verdict_to_flag(verdicts["1A"], items["1A"])
    check("critical -> tier 0", f_crit and f_crit["tier"] == 0)
    check("flag mode ADJ", f_crit and f_crit["mode"] == "ADJ")
    f_warn = adj.verdict_to_flag(verdicts["1B"], items["1B"])
    check("warn -> tier 1", f_warn and f_warn["tier"] == 1)
    f_ok = adj.verdict_to_flag(verdicts["1C"], items["1C"])
    check("faithful -> no flag", f_ok is None)


import json as _json


class _FakeBlock:
    def __init__(self, text):
        self.type = "text"
        self.text = text


class _FakeResp:
    def __init__(self, text):
        self.content = [_FakeBlock(text)]


class _FakeMessages:
    def __init__(self, payload):
        self._payload = payload
        self.calls = []

    def create(self, **kw):
        self.calls.append(kw)
        return _FakeResp(_json.dumps(self._payload))


class _FakeClient:
    def __init__(self, payload):
        self.messages = _FakeMessages(payload)


def test_claude_adjudicator_with_injected_client():
    payload = {"verdicts": [
        {"handle": "1A", "faithful": False, "severity": "critical",
         "issue": "TECHO->SHIP should be ROOF", "suggestion": "ROOF"},
        {"handle": "1C", "faithful": True, "severity": "ok", "issue": None, "suggestion": None},
    ]}
    fake = _FakeClient(payload)
    a = adj.ClaudeAdjudicator(client=fake)
    verdicts = a.adjudicate([_items()[0], _items()[2]], "EN-GB")
    check("claude returns parsed verdicts", len(verdicts) == 2, f"got {len(verdicts)}")
    check("claude verdict faithful flag", verdicts[0]["faithful"] is False)
    # structured-output call shape: model + json_schema output_config
    kw = fake.messages.calls[0]
    check("claude uses model", kw.get("model") == "claude-opus-4-8", kw.get("model"))
    check("claude uses json_schema output", kw["output_config"]["format"]["type"] == "json_schema")
    check("claude default model is opus (Tier-0 safe)", a.model == "claude-opus-4-8")


def main() -> int:
    tests = [
        test_filter_scope, test_mock_flags_wrong_passes_right,
        test_batch_advisory_and_nonmutating, test_batch_empty_scope,
        test_verdict_to_flag, test_claude_adjudicator_with_injected_client,
    ]
    for t in tests:
        print(f"\n[{t.__name__}]")
        t()
    print("\n" + "-" * 50)
    if _failures:
        print(f"FAILED: {len(_failures)} -> {_failures}")
        return 1
    print("ALL ADJUDICATOR TESTS PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
