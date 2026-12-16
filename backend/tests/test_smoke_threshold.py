"""The threshold of the real-DeepL smoke test is the number the engine really sends on its drawing.

engine/tests/real_deepl_smoke.py needs a key, so it never runs offline. It once demanded 30 translations
on a drawing that has 11 labels, so it could not pass. The labels sent to the translator do not depend on
the translator, so demo mode measures the number the real run must reach.

Runs under pytest or directly. No network.
"""
from __future__ import annotations

import importlib.util
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
ENGINE = REPO / "engine"


def test_smoke_threshold_is_reachable():
    from cadlingua.demo import DemoTranslator
    from cadlingua.engines.dxf_translator import DWGDXFTranslator
    spec = importlib.util.spec_from_file_location("real_deepl_smoke", ENGINE / "tests" / "real_deepl_smoke.py")
    smoke = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(smoke)
    engine = DWGDXFTranslator({"deepl_api_key": "demo", "target_lang": "DE", "source_lang": "auto",
                               "use_glossaries": False, "disable_langdetect": False})
    engine.translator = DemoTranslator()
    with tempfile.TemporaryDirectory() as tmp:
        engine.translate_document(ENGINE / "demo_corpus" / "demo_piece.dxf", Path(tmp) / "o.dxf")
    assert engine.failed_count == 0
    assert smoke.EXPECTED_TRANSLATED == engine.translated_count, (smoke.EXPECTED_TRANSLATED, engine.translated_count)
    assert 0 < smoke.EXPECTED_TRANSLATED <= engine.translated_count + engine.skipped_count


if __name__ == "__main__":
    test_smoke_threshold_is_reachable()
    print("  [PASS] the real-DeepL smoke threshold equals what demo mode measures")
