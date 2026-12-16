#!/usr/bin/env python3
"""A kept label is `preserved` only when it was kept on purpose.

Two rules used to report as `preserved`, with coverage `complete`, text the engine simply did
not handle:
  - labels written in a non-Latin script (the classifier only knows Latin letters): they were
    "no letters". They are now `unsupported` / `unsupported_script`;
  - with an English target, a label with one word from the English list and none from the
    Spanish one ("Gas inerte") was "already in the target language". It is now `needs_review`.
A lone Greek letter used as a symbol is still not a word. The same holds for the other language
the classifier knows: with a Spanish target, a Spanish label is not sent to translate.

Runs the real engine with a stand-in translator that records what it is given.

Run:  python engine/tests/test_classification_states.py
"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

import ezdxf

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from cadlingua.demo import DemoTranslator  # noqa: E402
from cadlingua.engines.dxf_translator import DWGDXFTranslator  # noqa: E402

CYRILLIC = "Клапан предохранительный"   # "safety valve" in Russian
CHINESE = "安全阀"                                             # "safety valve"
ONE_IDEOGRAPH = "阀"                                                   # "valve"
GREEK = "Βαλβίδα ασφαλείας"       # "safety valve" in Greek
MU = "μ"                                                             # a symbol, not a word
PHI_12 = "φ12"                                                        # phi before a diameter


class Recorder(DemoTranslator):
    def __init__(self) -> None:
        self.sent: list[str] = []

    def translate_text(self, text, target_lang="DE", **kwargs):
        self.sent.append(text)
        return super().translate_text(text, target_lang=target_lang, **kwargs)


def run(texts: list[str], target: str = "DE"):
    doc = ezdxf.new("R2018", setup=True)
    for i, text in enumerate(texts):
        doc.modelspace().add_text(text).set_placement((0, 10 * i))
    translator = Recorder()
    with tempfile.TemporaryDirectory() as tmp:
        src, out = Path(tmp) / "in.dxf", Path(tmp) / "out.dxf"
        doc.saveas(str(src))
        engine = DWGDXFTranslator({"deepl_api_key": "demo", "target_lang": target, "source_lang": "ES",
                                   "use_glossaries": False, "disable_langdetect": True, "demo": True})
        engine.translator = translator
        engine.translate_document(src, out)
    states = {label["original"]: (label["state"], label["reason"], label["final"])
              for label in engine.manifest["labels"]}
    return engine.manifest, states, translator


def test_non_latin_text_is_unsupported_not_preserved():
    manifest, states, translator = run([CYRILLIC, CHINESE, ONE_IDEOGRAPH, GREEK, MU, PHI_12, "BOMBA DE AGUA"])
    for text in (CYRILLIC, CHINESE, ONE_IDEOGRAPH, GREEK):
        assert states[text] == ("unsupported", "unsupported_script", text), (text, states[text])
    # a single Greek letter is a symbol: kept on purpose, as before
    assert states[MU][:2] == ("preserved", "no_letters"), states[MU]
    assert states[PHI_12][:2] == ("preserved", "no_letters"), states[PHI_12]
    assert states["BOMBA DE AGUA"][0] == "translated"
    assert translator.sent == ["BOMBA DE AGUA"], translator.sent
    assert manifest["counts"]["unsupported"] == 4 and manifest["coverage"] == "incomplete", manifest["counts"]
    print("  [PASS] Cyrillic, Chinese (also one ideograph) and Greek words: unsupported / unsupported_script, "
          "coverage incomplete; a lone Greek symbol stays preserved")


def test_guessed_already_in_target_language_is_to_review():
    spanish = ["Gas inerte", "Área técnica", "Pump motor arranque directo"]
    manifest, states, translator = run(spanish, target="EN-GB")
    for text in spanish:
        assert states[text] == ("needs_review", "already_in_target_language", text), (text, states[text])
    assert translator.sent == []
    assert manifest["coverage"] == "needs_review", manifest["coverage"]
    # the same labels with a German target are simply translated
    manifest, states, translator = run(spanish, target="DE")
    assert all(states[text][0] == "translated" for text in spanish), states
    print("  [PASS] target EN: 'Gas inerte' and the like are needs_review / already_in_target_language, "
          "not preserved; coverage needs_review")


def test_a_label_already_in_the_target_language_is_not_sent_for_spanish_either():
    """The rule existed for an English target only: Spanish into Spanish was sent to translate."""
    manifest, states, translator = run(["VALVULA DE CIERRE", "COOLING FAN"], target="ES")
    assert states["VALVULA DE CIERRE"] == ("needs_review", "already_in_target_language", "VALVULA DE CIERRE"), states
    assert states["COOLING FAN"][0] == "translated", states
    assert translator.sent == ["COOLING FAN"], translator.sent
    print("  [PASS] target ES: a Spanish label is not sent to translate (needs_review), an English one is")


class _Identity(Recorder):
    """Answers with the text it was given, as a translator does with a name or with text that is
    already in the target language."""

    def translate_text(self, text, target_lang="DE", **kwargs):
        self.sent.append(text)
        result = DemoTranslator.translate_text(self, text, target_lang=target_lang, **kwargs)
        result.text = text
        return result


def test_a_label_the_translator_returns_unchanged_is_not_translated():
    doc = ezdxf.new("R2018", setup=True)
    doc.modelspace().add_text("SCHALTSCHRANK DER ANLAGE")
    doc.modelspace().add_mtext("{\\fArial|b1;HAUPTSCHALTER DER ANLAGE}")
    translator = _Identity()
    with tempfile.TemporaryDirectory() as tmp:
        src, out = Path(tmp) / "in.dxf", Path(tmp) / "out.dxf"
        doc.saveas(str(src))
        engine = DWGDXFTranslator({"deepl_api_key": "demo", "target_lang": "DE", "source_lang": "ES",
                                   "use_glossaries": False, "disable_langdetect": True, "demo": True})
        engine.translator = translator
        engine.translate_document(src, out)
    labels = engine.manifest["labels"]
    assert len(translator.sent) == 2, translator.sent
    for label in labels:
        assert (label["state"], label["reason"]) == ("needs_review", "unchanged_by_translator"), label
        assert label["changed"] is False and label["final"] == label["original"], label
    assert engine.manifest["counts"]["translated"] == 0 and engine.manifest["coverage"] == "needs_review"
    assert (engine.translated_count, engine.skipped_count) == (0, 2)
    print("  [PASS] the translator returns the same text (TEXT and MTEXT): needs_review / "
          "unchanged_by_translator, not translated; counted as kept")


if __name__ == "__main__":
    import traceback
    tests = [test_a_label_the_translator_returns_unchanged_is_not_translated,
             test_non_latin_text_is_unsupported_not_preserved,
             test_guessed_already_in_target_language_is_to_review,
             test_a_label_already_in_the_target_language_is_not_sent_for_spanish_either]
    failed = 0
    for fn in tests:
        try:
            fn()
        except Exception as e:
            failed += 1
            print(f"  [FAIL] {fn.__name__}: {e!r}"[:300])
            traceback.print_exc(limit=3)
    print(f"\nclassification-states: {len(tests) - failed}/{len(tests)} passed.")
    sys.exit(1 if failed else 0)
