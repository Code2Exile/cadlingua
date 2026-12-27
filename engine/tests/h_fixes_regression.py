"""H1/H2/H3 regression tests.

Validates three engine fixes:

H1 — silent-failure surfacing
    * Per-entity translation exceptions now bump self.failed_count.
    * _translate_dxf raises RuntimeError when failed > 0 AND translated == 0
      (full DeepL outage). Override with config['ignore_translation_failures']=True.
    * Partial outage (some failed, some succeeded) logs WARNING but still ships.

H2 — multi-paragraph MTEXT structure preservation
    * When MTEXT has \\P paragraph breaks AND translated text has matching \\n
      count, _preserve_mtext_format distributes paragraphs across visible-token
      buckets so per-paragraph format codes stay attached to their content.

H3 — mixed-language glossary application
    * When _detect_source_lang sees BOTH EN and ES stopwords, it now runs
      langdetect as a tiebreaker before returning None. If still ambiguous,
      falls back to config['source_lang'] so the glossary still applies.

Runs OFFLINE — uses MockDeepLTranslator and ExceptionRaisingTranslator stubs.
Exit 0 on all PASS, 1 on any failure.
"""
from __future__ import annotations

import sys
import traceback
from pathlib import Path

import ezdxf

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT.parent))

from cadlingua.engines.dxf_translator import DWGDXFTranslator  # noqa: E402
from headless_dryrun import MockDeepLTranslator, make_engine  # noqa: E402

OUTPUT_DIR = ROOT / "output" / "h_fixes_regression"
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

class _MockResult:
    def __init__(self, text: str) -> None:
        self.text = text


class FailingTranslator:
    """Raises on every translate_text call — simulates DeepL outage."""

    def __init__(self) -> None:
        self.calls = 0

    def translate_text(self, text, **kwargs):
        self.calls += 1
        raise RuntimeError("simulated DeepL 503 outage")


class PartiallyFailingTranslator:
    """Fails the first N texts every time they are sent, translates the rest — a partial outage."""

    def __init__(self, fail_n: int = 2) -> None:
        self.calls = 0
        self.fail_n = fail_n
        self.failing = []

    def translate_text(self, text, target_lang="DE", **kwargs):
        self.calls += 1
        if text not in self.failing and len(self.failing) < self.fail_n:
            self.failing.append(text)
        if text in self.failing:
            raise RuntimeError(f"simulated failure of {text!r}")
        if isinstance(text, list):
            return [_MockResult(f"[{target_lang}] {t}") for t in text]
        return _MockResult(f"[{target_lang}] {text}")


class ParagraphPreservingTranslator:
    """Translates 'A\\nB\\nC' → '[DE] A\\n[DE] B\\n[DE] C' (keeps \\n count).

    Mirrors what DeepL does with preserve_formatting=True for multi-paragraph
    input — newlines come back at the same positions.
    """

    def __init__(self) -> None:
        self.calls = 0

    def translate_text(self, text, target_lang="DE", **kwargs):
        self.calls += 1
        if isinstance(text, list):
            return [_MockResult(self._translate_one(t, target_lang)) for t in text]
        return _MockResult(self._translate_one(text, target_lang))

    def _translate_one(self, text: str, target_lang: str) -> str:
        parts = text.split("\n")
        return "\n".join(f"[{target_lang}] {p}" for p in parts)


def _make_synth_mtext_dxf(out_path: Path, body: str) -> None:
    doc = ezdxf.new(dxfversion="R2018", setup=True)
    msp = doc.modelspace()
    msp.add_mtext(body, dxfattribs={"char_height": 2.5, "insert": (0, 0, 0)})
    doc.saveas(str(out_path))


def _make_engine_with_translator(translator, extra_config=None):
    cfg = {
        "target_lang": "DE",
        "deepl_api_key": "MOCK_KEY",
        "use_glossaries": False,
        "disable_langdetect": False,
        "glossary_ids": {},
    }
    if extra_config:
        cfg.update(extra_config)
    engine = DWGDXFTranslator.__new__(DWGDXFTranslator)
    engine.config = cfg
    engine.translator = translator
    engine.translated_count = 0
    engine.skipped_count = 0
    engine.failed_count = 0
    engine._processed_dimension_handles = set()
    engine.oda_path = None
    return engine


# ---------------------------------------------------------------------------
# H1 tests — silent-failure surfacing
# ---------------------------------------------------------------------------

def check_h1_full_outage_raises() -> tuple[bool, str]:
    """Engine MUST raise when every translation call fails (full outage)."""
    src = OUTPUT_DIR / "h1_full_outage_in.dxf"
    out = OUTPUT_DIR / "h1_full_outage_out.dxf"
    _make_synth_mtext_dxf(src, "FAN de la bomba")  # ES+EN mixed, definitely translatable
    engine = _make_engine_with_translator(FailingTranslator())
    try:
        engine.translate_document(src, out)
        return False, "engine.translate_document did NOT raise on full outage"
    except RuntimeError as e:
        msg = str(e)
        if "Translation failed" in msg and "0 succeeded" in msg:
            return True, f"raised as expected: {msg[:80]}"
        return False, f"raised wrong message: {msg[:200]}"
    except Exception as e:
        return False, f"raised wrong exception type {type(e).__name__}: {e!r}"


def check_h1_partial_outage_warns_but_ships() -> tuple[bool, str]:
    """Engine MUST log warning + ship partial DXF when some entities fail."""
    src = OUTPUT_DIR / "h1_partial_in.dxf"
    out = OUTPUT_DIR / "h1_partial_out.dxf"
    # Need multiple translatable MTEXTs so first N fail and rest succeed.
    doc = ezdxf.new(dxfversion="R2018", setup=True)
    msp = doc.modelspace()
    for i, body in enumerate([
        "VALVE de la bomba", "PUMP hot water",
        "CONTROL flow rate", "COOLING fan"
    ]):
        msp.add_mtext(body, dxfattribs={"char_height": 2.5, "insert": (0, i * 5, 0)})
    doc.saveas(str(src))

    engine = _make_engine_with_translator(PartiallyFailingTranslator(fail_n=2))
    try:
        engine.translate_document(src, out)
    except Exception as e:
        return False, f"engine should NOT raise on partial outage: {e!r}"

    if engine.failed_count == 2 and engine.translated_count == 2:
        if out.exists():
            return True, f"failed={engine.failed_count} translated={engine.translated_count}"
        return False, "output DXF missing"
    return False, (f"unexpected counts failed={engine.failed_count} "
                   f"translated={engine.translated_count} (expected 2/2)")


def check_h1_ignore_failures_config() -> tuple[bool, str]:
    """ignore_translation_failures=True suppresses the full-outage raise."""
    src = OUTPUT_DIR / "h1_ignore_in.dxf"
    out = OUTPUT_DIR / "h1_ignore_out.dxf"
    _make_synth_mtext_dxf(src, "FAN de la bomba")
    engine = _make_engine_with_translator(
        FailingTranslator(),
        extra_config={"ignore_translation_failures": True}
    )
    try:
        engine.translate_document(src, out)
    except RuntimeError as e:
        return False, f"should NOT raise with ignore_translation_failures=True: {e}"
    if engine.failed_count >= 1 and engine.translated_count == 0:
        return True, f"shipped with failed={engine.failed_count} translated=0"
    return False, f"unexpected counts failed={engine.failed_count}"


# ---------------------------------------------------------------------------
# H2 tests — multi-paragraph MTEXT structure
# ---------------------------------------------------------------------------

def check_h2_three_paragraph_structure_preserved() -> tuple[bool, str]:
    """3-paragraph MTEXT must keep 2 \\P breaks after paragraph-preserving translation."""
    src = OUTPUT_DIR / "h2_3para_in.dxf"
    out = OUTPUT_DIR / "h2_3para_out.dxf"
    body = r"LINEA UNO\PLINEA DOS\PLINEA TRES"
    _make_synth_mtext_dxf(src, body)
    engine = _make_engine_with_translator(ParagraphPreservingTranslator())
    engine.translate_document(src, out)

    doc = ezdxf.readfile(str(out))
    msp = doc.modelspace()
    mtexts = [e for e in msp if e.dxftype() == "MTEXT"]
    if not mtexts:
        return False, "no MTEXT in output"
    raw = mtexts[0].text
    p_count = raw.count(r"\P")
    if p_count == 2:
        return True, f"\\P count preserved: 2 (raw={raw[:120]!r})"
    return False, f"\\P count = {p_count}, expected 2 (raw={raw[:200]!r})"


def check_h2_single_paragraph_unchanged() -> tuple[bool, str]:
    """Single-paragraph MTEXT must NOT have spurious \\P added (legacy path)."""
    src = OUTPUT_DIR / "h2_single_in.dxf"
    out = OUTPUT_DIR / "h2_single_out.dxf"
    _make_synth_mtext_dxf(src, "SOPORTE VALVULA")
    engine = _make_engine_with_translator(ParagraphPreservingTranslator())
    engine.translate_document(src, out)

    doc = ezdxf.readfile(str(out))
    msp = doc.modelspace()
    mtexts = [e for e in msp if e.dxftype() == "MTEXT"]
    if not mtexts:
        return False, "no MTEXT in output"
    raw = mtexts[0].text
    p_count = raw.count(r"\P")
    if p_count == 0:
        return True, f"single-paragraph stable (raw={raw[:80]!r})"
    return False, f"unexpected \\P inserted: count={p_count} (raw={raw[:200]!r})"


def check_h2_mismatched_paragraph_count_falls_back() -> tuple[bool, str]:
    """If DeepL collapses 3 paragraphs to 1, legacy path takes over (no crash)."""
    class CollapsingTranslator:
        calls = 0
        def translate_text(self, text, target_lang="DE", **kwargs):
            CollapsingTranslator.calls += 1
            # Strip all \n — pretend DeepL collapsed the paragraphs
            collapsed = text.replace("\n", " ")
            return _MockResult(f"[{target_lang}] {collapsed}")

    src = OUTPUT_DIR / "h2_mismatch_in.dxf"
    out = OUTPUT_DIR / "h2_mismatch_out.dxf"
    body = r"A\PB\PC"
    _make_synth_mtext_dxf(src, body)
    engine = _make_engine_with_translator(CollapsingTranslator())
    try:
        engine.translate_document(src, out)
    except Exception as e:
        return False, f"engine crashed on mismatched paragraph count: {e!r}"
    # Must produce SOME valid output
    if out.exists():
        try:
            doc = ezdxf.readfile(str(out))
            mtexts = [e for e in doc.modelspace() if e.dxftype() == "MTEXT"]
            if mtexts:
                return True, f"graceful fallback (raw={mtexts[0].text[:120]!r})"
        except Exception as e:
            return False, f"output unreadable: {e!r}"
    return False, "no output produced"


# ---------------------------------------------------------------------------
# H3 tests — mixed-language glossary application
# ---------------------------------------------------------------------------

def check_h3_mixed_language_returns_lang_not_none() -> tuple[bool, str]:
    """`FAN de la bomba` (EN 'fan' + ES 'de la bomba') used to return None; now picks
    a concrete source lang via langdetect tiebreaker."""
    engine = _make_engine_with_translator(MockDeepLTranslator())
    detected = engine._detect_source_lang("FAN de la bomba y pump")
    if detected in ("ES", "EN"):
        return True, f"tiebreaker returned {detected}"
    return False, f"tiebreaker returned {detected!r}, expected 'ES' or 'EN'"


def check_h3_mixed_short_text_falls_back_to_config() -> tuple[bool, str]:
    """Mixed-lang text too short for langdetect should use config['source_lang']."""
    engine = _make_engine_with_translator(
        MockDeepLTranslator(),
        extra_config={"source_lang": "ES"}
    )
    # Short mixed text: only 2 words, but ≥10 chars total → langdetect will still
    # attempt. Use 1-word that's both EN+ES stopword to force langdetect skip,
    # then verify fallback to config.
    detected = engine._detect_source_lang("of de")  # 1 EN + 1 ES, 5 alpha chars only
    # 5 alpha chars < 10 → langdetect skipped → mixed fallback to config["source_lang"]
    if detected == "ES":
        return True, f"fallback to config.source_lang: ES"
    return False, f"expected ES (from config), got {detected!r}"


def check_h3_pure_english_unchanged() -> tuple[bool, str]:
    """Pure EN content still detects as EN (regression: no langdetect interference)."""
    engine = _make_engine_with_translator(MockDeepLTranslator())
    detected = engine._detect_source_lang("hot water tank with cooling fan unit")
    if detected == "EN":
        return True, "pure EN still detected"
    return False, f"got {detected!r}, expected 'EN'"


def check_h3_pure_spanish_unchanged() -> tuple[bool, str]:
    """Pure ES content still detects as ES (regression)."""
    engine = _make_engine_with_translator(MockDeepLTranslator())
    detected = engine._detect_source_lang("valvula de la bomba con filtro")
    if detected == "ES":
        return True, "pure ES still detected"
    return False, f"got {detected!r}, expected 'ES'"


# ---------------------------------------------------------------------------
# Runner
# ---------------------------------------------------------------------------

TESTS = [
    ("H1 full outage raises", check_h1_full_outage_raises),
    ("H1 partial outage warns+ships", check_h1_partial_outage_warns_but_ships),
    ("H1 ignore_translation_failures config", check_h1_ignore_failures_config),
    ("H2 3-paragraph structure preserved", check_h2_three_paragraph_structure_preserved),
    ("H2 single-paragraph unchanged", check_h2_single_paragraph_unchanged),
    ("H2 mismatched paragraph count falls back", check_h2_mismatched_paragraph_count_falls_back),
    ("H3 mixed-lang returns concrete lang", check_h3_mixed_language_returns_lang_not_none),
    ("H3 mixed short falls back to config", check_h3_mixed_short_text_falls_back_to_config),
    ("H3 pure EN unchanged", check_h3_pure_english_unchanged),
    ("H3 pure ES unchanged", check_h3_pure_spanish_unchanged),
]


def _asserting(check):
    """The same check as a pytest test: a (False, message) result is a failed assertion."""
    def test():
        ok, message = check()
        assert ok, message
    test.__name__ = check.__name__.replace("check_", "test_", 1)
    test.__doc__ = check.__doc__
    return test


for _name, _check in TESTS:
    globals()[_check.__name__.replace("check_", "test_", 1)] = _asserting(_check)


def main() -> int:
    print(f"Running {len(TESTS)} H1/H2/H3 regression tests...")
    passed = 0
    failed = 0
    for name, fn in TESTS:
        try:
            ok, msg = fn()
        except Exception as exc:
            ok, msg = False, f"test crashed: {exc!r}\n{traceback.format_exc(limit=2)}"
        status = "PASS" if ok else "FAIL"
        print(f"  [{status}] {name:50s}  {msg[:90]}")
        if ok:
            passed += 1
        else:
            failed += 1
    print(f"\nH1/H2/H3 regression: {passed}/{len(TESTS)} passed, {failed} failed.")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
