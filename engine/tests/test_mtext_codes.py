#!/usr/bin/env python3
"""MTEXT inline codes: what the translator receives is what a person reads.

An underlined heading (`\\L ... \\l`), an overlined or struck-through one (`\\O`, `\\K`) is text,
not part of a format code. The tokenizer used to look for a ";" after those codes and swallowed
everything up to the next one: the heading was never sent to the translator, stayed in the source
language, and the manifest still said `translated` and `complete`.

Runs the real engine with a stand-in translator that records what it is given (no key, no network).

Run:  python engine/tests/test_mtext_codes.py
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
from cadlingua.inventory import Inventory  # noqa: E402
from cadlingua.mtext import mtext_plain, tokenize_mtext  # noqa: E402


class Recorder(DemoTranslator):
    """Marks every paragraph with the target language and keeps what it was asked to translate."""

    def __init__(self) -> None:
        self.sent: list[str] = []

    def translate_text(self, text, target_lang="DE", **kwargs):
        self.sent.append(text)
        result = super().translate_text(text, target_lang=target_lang, **kwargs)
        result.text = "\n".join(f"[{target_lang}] {part}" for part in text.split("\n"))
        return result


def run(contents: list[str], target: str = "DE", version: str = "R2018", translator=None):
    """Translate a drawing with one MTEXT per entry; returns (manifest, translator, saved texts)."""
    doc = ezdxf.new(version, setup=True)
    for i, content in enumerate(contents):
        doc.modelspace().add_mtext(content, dxfattribs={"char_height": 2.5, "insert": (0, 10 * i)})
    translator = translator or Recorder()
    with tempfile.TemporaryDirectory() as tmp:
        src, out = Path(tmp) / "in.dxf", Path(tmp) / "out.dxf"
        doc.saveas(str(src))
        engine = DWGDXFTranslator({"deepl_api_key": "demo", "target_lang": target, "source_lang": "ES",
                                   "use_glossaries": False, "disable_langdetect": True, "demo": True})
        engine.translator = translator
        engine.translate_document(src, out)
        saved = list(Inventory(ezdxf.readfile(str(out))).texts().values())
    return engine.manifest, translator, saved


HEADING = "\\LDETALLE DE MONTAJE\\l\\P\\fArial|b0;Tubo de acero inoxidable"


def test_two_character_codes_do_not_swallow_text():
    assert mtext_plain(HEADING) == "DETALLE DE MONTAJE\nTubo de acero inoxidable"
    assert mtext_plain("\\LVálvula de seguridad\\l; revisar cada año") == "Válvula de seguridad; revisar cada año"
    assert mtext_plain("\\OSin presión\\o y con ;caudal") == "Sin presión y con ;caudal"
    assert mtext_plain("\\KAnulado\\k: ver plano 2;") == "Anulado: ver plano 2;"
    # codes that do end at a ";" are still read whole
    assert mtext_plain("\\fArial|b1|i0;Texto \\H1.5x;alto \\C1;rojo") == "Texto alto rojo"
    raws = [t["raw"] for t in tokenize_mtext("\\LA\\l")]
    assert raws == ["\\L", "A", "\\l"], raws
    print("  [PASS] \\L \\l \\O \\o \\K \\k are two characters; the text after them stays visible")


def test_underlined_heading_reaches_the_translator_and_keeps_its_format():
    manifest, translator, saved = run([HEADING, "\\LNOTAS GENERALES\\l"])
    assert translator.sent == ["DETALLE DE MONTAJE\nTubo de acero inoxidable", "NOTAS GENERALES"], translator.sent
    first, second = manifest["labels"]
    assert first["final"] == "\\L[DE] DETALLE DE MONTAJE\\l\\P\\fArial|b0;[DE] Tubo de acero inoxidable", first["final"]
    assert second["final"] == "\\L[DE] NOTAS GENERALES\\l", second["final"]
    assert (first["state"], second["state"]) == ("translated", "translated")
    assert manifest["coverage"] == "complete" and manifest["validation"]["status"] == "passed"
    assert saved == [first["final"], second["final"]], saved
    print("  [PASS] underlined heading: sent to the translator, written back inside \\L...\\l, body after it")


def test_non_breaking_space_is_read_and_written_back():
    manifest, translator, saved = run(["Tubo\\~de\\~acero inoxidable"])
    assert translator.sent == ["Tubo\u00a0de\u00a0acero inoxidable"], translator.sent
    label = manifest["labels"][0]
    # it used to come out as a literal backslash-tilde drawn in the label: "Tubo\\\\~de\\\\~acero"
    assert label["final"] == "[DE] Tubo\\~de\\~acero inoxidable" == saved[0], (label["final"], saved)
    assert (label["state"], label["reason"]) == ("translated", "translated"), label
    print("  [PASS] \\~ reaches the translator as a non-breaking space and is written back as \\~")


class _PlainSpaces(Recorder):
    """A translator that turns non-breaking spaces into plain ones and joins paragraphs."""

    def translate_text(self, text, target_lang="DE", **kwargs):
        result = super().translate_text(text, target_lang=target_lang, **kwargs)
        result.text = f"[{target_lang}] " + text.replace("\u00a0", " ").replace("\n", " ")
        return result


def test_format_that_moved_or_was_lost_is_to_review_not_translated():
    moved = ["Tubo {\\C1;rojo} de acero",              # colour around one word
             "Texto \\H1.5x;alto y normal",            # height from the middle on
             "Antes \\Lsubrayado\\l y despues"]       # underline around one word
    kept = ["{\\fArial|b1;TUBO DE ACERO}",             # format around the whole label
            "\\H2.5x;TITULO DEL PLANO\\P\\H1.5x;Texto del plano",   # one format per paragraph
            HEADING]
    manifest, _, saved = run(moved + kept)
    states = [(label["state"], label["reason"]) for label in manifest["labels"]]
    assert states[:3] == [("needs_review", "inline_format_moved")] * 3, states[:3]
    assert states[3:] == [("translated", "translated")] * 3, states[3:]
    assert saved[0] == "[DE] Tubo rojo de acero{\\C1;}", saved[0]     # what is written: colour stranded
    assert manifest["coverage"] == "needs_review", manifest["coverage"]

    manifest, _, saved = run(["Tubo\\~de\\~acero inoxidable", "Linea uno\\PLinea dos\\PLinea tres",
                              "Columna uno\\NColumna dos"], translator=_PlainSpaces())
    states = [(label["state"], label["reason"]) for label in manifest["labels"]]
    assert states == [("needs_review", "inline_format_moved")] * 3, states
    assert saved == ["[DE] Tubo de acero inoxidable", "[DE] Linea uno Linea dos Linea tres",
                     "[DE] Columna uno Columna dos"], saved
    print("  [PASS] a code between two pieces of text, a lost non-breaking space, paragraph break or "
          "column break: needs_review / inline_format_moved; format around a whole label or line: translated")


def test_a_column_break_separates_the_lines_and_stays_in_place():
    """`\\N` starts a new column. Read as nothing, it glued the last word of one column to the
    first of the next ("Line 1Line 2" went to the translator) and was written back after the text."""
    assert mtext_plain("Columna 1\\NColumna 2; fin") == "Columna 1\nColumna 2; fin"
    assert mtext_plain("<>\\X(REF)") == "<>\n(REF)"                    # the wrap of a dimension text
    contents = ["Linea uno\\NLinea dos",
                "Linea 1\\PLinea 2\\NLinea 3\\PLinea 4",
                "\\fArial|b1;TITULO\\N\\fArial|b0;Texto de la segunda columna"]
    manifest, translator, saved = run(contents)
    assert sorted(translator.sent) == ["Linea 1\nLinea 2\nLinea 3\nLinea 4", "Linea uno\nLinea dos",
                                       "TITULO\nTexto de la segunda columna"], translator.sent
    assert saved == ["[DE] Linea uno\\N[DE] Linea dos",
                     "[DE] Linea 1\\P[DE] Linea 2\\N[DE] Linea 3\\P[DE] Linea 4",
                     "\\fArial|b1;[DE] TITULO\\N\\fArial|b0;[DE] Texto de la segunda columna"], saved
    assert [(label["state"], label["reason"]) for label in manifest["labels"]] == [("translated", "translated")] * 3
    assert manifest["coverage"] == "complete" and manifest["validation"]["status"] == "passed"
    print("  [PASS] column break: the translator gets the two lines apart, and the break is written back "
          "where it was, each column keeping its own format")


class _ExtraLine(Recorder):
    """A translator that answers with one line more than it was given."""

    def translate_text(self, text, target_lang="DE", **kwargs):
        result = super().translate_text(text, target_lang=target_lang, **kwargs)
        result.text += f"\n[{target_lang}] extra"
        return result


def test_a_break_before_or_after_the_text_stays_where_it_was():
    """A column or paragraph break that opens or closes the label is not a line of the translation
    (the translator gets the text with nothing around it). Counted as one, it found no translated
    line to go with it and was dropped from the drawing; and with a translator that answered one
    line too many, the real translation was thrown away and the extra line written as `translated`."""
    contents = ["\\NLinea uno", "Linea uno\\N", "\\PLinea uno", "Linea uno\\P", "\\XLinea uno",
                "\\N\\fArial|b1;TITULO\\N\\fArial|b0;Texto de la columna\\N",    # edges and one inside
                "Linea uno\\P{\\C1; }"]                                          # a blank after the break
    manifest, translator, saved = run(contents)
    # The same text on six labels is sent once.
    assert sorted(translator.sent) == ["Linea uno", "TITULO\nTexto de la columna"], translator.sent
    assert saved == ["\\N[DE] Linea uno", "[DE] Linea uno\\N", "\\P[DE] Linea uno", "[DE] Linea uno\\P",
                     "\\X[DE] Linea uno",
                     "\\N\\fArial|b1;[DE] TITULO\\N\\fArial|b0;[DE] Texto de la columna\\N",
                     "[DE] Linea uno\\P{\\C1; }"], saved
    states = [(label["state"], label["reason"]) for label in manifest["labels"]]
    assert states == [("translated", "translated")] * len(contents), states
    assert manifest["coverage"] == "complete" and manifest["validation"]["status"] == "passed"

    manifest, _, saved = run(["\\NLinea uno", "\\PLinea uno", "Linea uno\\N"], translator=_ExtraLine())
    assert saved == ["\\N[DE] Linea uno\\P[DE] extra", "\\P[DE] Linea uno\\P[DE] extra",
                     "[DE] Linea uno\\P[DE] extra\\N"], saved       # nothing the translator said is lost
    states = [(label["state"], label["reason"]) for label in manifest["labels"]]
    assert states == [("needs_review", "inline_format_moved")] * 3, states
    assert manifest["coverage"] == "needs_review"
    print("  [PASS] a break before the first text or after the last one is written back in its place and "
          "the label is translated; with a translator that adds a line the label is needs_review and "
          "its translation is kept")


if __name__ == "__main__":
    import traceback
    tests = [test_two_character_codes_do_not_swallow_text,
             test_underlined_heading_reaches_the_translator_and_keeps_its_format,
             test_non_breaking_space_is_read_and_written_back,
             test_format_that_moved_or_was_lost_is_to_review_not_translated,
             test_a_column_break_separates_the_lines_and_stays_in_place,
             test_a_break_before_or_after_the_text_stays_where_it_was]
    failed = 0
    for fn in tests:
        try:
            fn()
        except Exception as e:
            failed += 1
            print(f"  [FAIL] {fn.__name__}: {e}")
            traceback.print_exc(limit=3)
    print(f"\nmtext-codes: {len(tests) - failed}/{len(tests)} passed.")
    sys.exit(1 if failed else 0)
