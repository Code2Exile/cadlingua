from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cadlingua.engines.dxf_translator import DWGDXFTranslator


def make_engine() -> DWGDXFTranslator:
    engine = DWGDXFTranslator.__new__(DWGDXFTranslator)
    engine.config = {
        "target_lang": "DE",
        "glossary_ids": {
            "ES-DE": "es-de-id",
            "EN-DE": "en-de-id",
        },
    }
    return engine


def test_classifier_and_glossary_routing() -> None:
    engine = make_engine()
    assert engine._should_translate_text("PUMP 5 kW")
    assert not engine._should_translate_text("%%C535")
    # Brand-name preservation is not hardcoded — it lives in
    # config. Default (no domain pack) → generic → TRANSLATABLE; with a pack that supplies
    # preserve_proper_nouns → preserved. This proves the coupling moved code→config.
    assert engine._should_translate_text("ACME WIDGETS")  # generic default → translatable
    eng_pack = DWGDXFTranslator.__new__(DWGDXFTranslator)
    eng_pack.config = {"target_lang": "DE", "domain": {"preserve_proper_nouns": ["ACME", "WIDGETS"]}}
    assert not eng_pack._should_translate_text("ACME WIDGETS")  # with pack → preserved

    kwargs = engine._translation_kwargs("PUMP 5 kW")
    assert kwargs["target_lang"] == "DE"
    assert kwargs["source_lang"] == "EN"
    assert kwargs["glossary"] == "en-de-id"

    kwargs = engine._translation_kwargs("PLACA DE SOPORTE")
    assert kwargs["target_lang"] == "DE"
    assert kwargs["source_lang"] == "ES"
    assert kwargs["glossary"] == "es-de-id"


def test_protected_tokens_roundtrip() -> None:
    engine = make_engine()
    protected, tokens = engine._protect_translation_tokens("FLOW 1250 m3/h 4,5 MW")
    assert "m3/h" not in protected
    assert "4,5 MW" not in protected
    restored = engine._restore_translation_tokens(protected, tokens)
    assert restored == "FLOW 1250 m3/h 4,5 MW"


class _MockResult:
    def __init__(self, text: str) -> None:
        self.text = text


class _AmgdtMockTranslator:
    """Mocks DeepL.translate_text. Returns canned German translations and
    asserts the input text does NOT have a glued lowercase glyph prefix
    (`qCONVEYOR`) — that's the bug class."""

    TABLE = {
        "CONVEYOR": "FÖRDERBAND",
        "CONVEYOR\nLOADING & MAINTENANCE\nPOSITION": "FÖRDERBAND\nBESCHICKUNG & WARTUNG\nPOSITION",
        "ROTATION POSITION": "DREHPOSITION",
    }

    def __init__(self) -> None:
        self.calls: list[str] = []

    def translate_text(self, text, **kwargs):
        self.calls.append(text)
        # Canary: if any input still has glued q-prefix, fail loud.
        if text and text[0].islower() and len(text) > 1 and text[1].isupper():
            raise AssertionError(f"glued symbol prefix leaked into DeepL: {text!r}")
        return _MockResult(self.TABLE.get(text, text))


def test_translate_string_pass_through() -> None:
    """architecture: _translate_string is now a pure DeepL pass-through
    (plus SHORT_DIRECT_TRANSLATIONS override). Symbol-glyph prefix handling
    moved to _translate_mtext_entity."""
    engine = make_engine()
    engine.translator = _AmgdtMockTranslator()
    assert engine._translate_string("CONVEYOR") == "FÖRDERBAND"
    # qCONVEYOR now reaches DeepL — but our mock will fail loud,
    # because real callers should strip in _translate_mtext_entity FIRST.
    try:
        engine._translate_string("qCONVEYOR")
        raised = False
    except AssertionError:
        raised = True
    assert raised, "mock should fire canary on glued prefix reaching DeepL"


def test_has_symbol_font_detection() -> None:
    """C3.1: _has_symbol_font detects AMGDT-class fonts and ignores others."""
    engine = make_engine()
    assert engine._has_symbol_font(r"{\Famgdt|c0;qCONVEYOR}") is True
    assert engine._has_symbol_font(r"{\FAMGDT|c0;qX}") is True   # case-insensitive
    assert engine._has_symbol_font(r"{\Fgdt|c0;something}") is True
    assert engine._has_symbol_font(r"{\Famgdtsym|c0;X}") is True
    assert engine._has_symbol_font(r"{\Farial|c0;HELLO}") is False  # arial not symbol
    assert engine._has_symbol_font(r"plain text no font code") is False
    assert engine._has_symbol_font("") is False


def test_symbol_prefix_regex_invariants() -> None:
    """The prefix regex requires [a-z][A-Z]{2,}: filters out short-uppercase
    tokens like `qX` and capitalized words like `iPhone`."""
    engine = make_engine()
    assert engine._SYMBOL_PREFIX_RX.match("qX") is None
    assert engine._SYMBOL_PREFIX_RX.match("iPhone") is None
    assert engine._SYMBOL_PREFIX_RX.match("CONVEYOR") is None
    assert engine._SYMBOL_PREFIX_RX.match("qCONVEYOR") is not None
    assert engine._SYMBOL_PREFIX_RX.match("qROTATION") is not None


PACK = Path(__file__).resolve().parents[2] / "public_corpus" / "domains" / "titleblock_es_de.json"


def make_engine_with_pack() -> DWGDXFTranslator:
    engine = make_engine()
    engine.config["domain_pack"] = str(PACK)
    return engine


def test_core_has_no_fixed_short_words() -> None:
    """V16: without a domain pack the core carries no language-specific word."""
    engine = make_engine()
    assert DWGDXFTranslator.SHORT_TRANSLATABLE_WORDS == frozenset()
    assert DWGDXFTranslator.SHORT_DIRECT_TRANSLATIONS == {}
    assert engine._should_translate_text("PESO") is False
    assert engine._should_translate_text("DE") is False
    assert engine._merged_short_direct_translations() == {}


def test_short_words_come_from_the_domain_pack() -> None:
    """With the example title-block pack, PESO and DE are sent to translation."""
    engine = make_engine_with_pack()
    assert engine._should_translate_text("PESO") is True
    assert engine._should_translate_text("DE") is True
    # negatives: still preserved
    assert engine._should_translate_text("REV") is False
    assert engine._should_translate_text("MAX") is False


def test_short_translatable_words_config_extension() -> None:
    """C3.2: cfg['short_translatable_words'] adds extra short words at runtime
    without modifying engine class. New project with HOJA cajetin label can:
    cfg['short_translatable_words'] = ['HOJA']."""
    engine = make_engine()
    engine.config["short_translatable_words"] = ["HOJA", "esc"]  # mixed case OK
    assert engine._should_translate_text("HOJA") is True
    assert engine._should_translate_text("ESC") is True  # uppercased internally
    assert engine._should_translate_text("REV") is False  # still preserved


def test_short_direct_translations() -> None:
    """The pack's fixed answer gives 'Hoja 1 DE 2' -> 'VON'; without the pack the word goes to DeepL;
    cfg['short_direct_translations'] adds more and wins over the pack."""
    engine = make_engine()
    engine.translator = _AmgdtMockTranslator()
    assert engine._translate_string("DE") != "VON"          # core: no fixed answer
    engine = make_engine_with_pack()
    engine.translator = _AmgdtMockTranslator()
    assert engine._translate_string("DE") == "VON"
    engine.config["short_direct_translations"] = {("HOJA", "DE"): "BLATT"}
    assert engine._translate_string("HOJA") == "BLATT"
    assert engine._translate_string("DE") == "VON"           # the pack answer is not lost
    engine.config["short_direct_translations"] = {"DE|DE": "ZU"}
    assert engine._translate_string("DE") == "ZU"            # config wins over the pack


if __name__ == "__main__":
    test_classifier_and_glossary_routing()
    test_protected_tokens_roundtrip()
    test_translate_string_pass_through()
    test_has_symbol_font_detection()
    test_symbol_prefix_regex_invariants()
    test_core_has_no_fixed_short_words()
    test_short_words_come_from_the_domain_pack()
    test_short_translatable_words_config_extension()
    test_short_direct_translations()
    print("offline smoke: OK")
