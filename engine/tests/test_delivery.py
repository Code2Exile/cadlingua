#!/usr/bin/env python3
"""What is on disk after a run matches what the manifest and the summary say.

  - When the translator fails for every label, nothing is written under the requested name and
    the manifest says `aborted`. It used to leave the untranslated drawing there, next to a
    manifest that said `delivered`.

Runs the real engine with stand-in translators (no key, no network).

Run:  python engine/tests/test_delivery.py
"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

import ezdxf

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from cadlingua import demo, runtime  # noqa: E402
from cadlingua.demo import DemoTranslator  # noqa: E402

CONFIG = {"deepl_api_key": "demo", "target_lang": "DE", "source_lang": "ES", "use_glossaries": False,
          "disable_langdetect": True, "demo": True}


class Failing(DemoTranslator):
    def translate_text(self, text, target_lang="DE", **kwargs):
        raise RuntimeError("simulated outage")


def drawing(path: Path, texts=("TAPA DEL DEPOSITO", "VALVULA DE SEGURIDAD", "R5"), version="R2018") -> None:
    doc = ezdxf.new(version, setup=True)
    for i, text in enumerate(texts):
        doc.modelspace().add_text(text).set_placement((0, 10 * i))
    doc.saveas(str(path))


def translate(src: Path, out: Path, translator_class=None, **config):
    """runtime.translate_file (what the CLI calls) with a stand-in translator class."""
    saved = demo.DemoTranslator
    if translator_class is not None:
        demo.DemoTranslator = translator_class
    try:
        return runtime.translate_file(src, out, {**CONFIG, **config})
    finally:
        demo.DemoTranslator = saved


def test_total_translator_failure_delivers_nothing():
    with tempfile.TemporaryDirectory() as tmp:
        src, out = Path(tmp) / "in.dxf", Path(tmp) / "out_DE.dxf"
        drawing(src)
        try:
            translate(src, out, Failing)
            raise AssertionError("a total translator failure must raise")
        except RuntimeError as exc:
            assert "Translation failed for all 2" in str(exc) and "Nothing was written" in str(exc), str(exc)
        assert not out.exists(), "an untranslated drawing was left under the requested name"
        assert sorted(p.name for p in Path(tmp).iterdir()) == ["in.dxf", "out_DE.dxf.manifest.json"]
        manifest = json.loads((Path(tmp) / "out_DE.dxf.manifest.json").read_text(encoding="utf-8"))
        assert manifest["delivery"] == "aborted" and manifest["output"] is None, manifest["delivery"]
        assert manifest["validation"] is None and manifest["coverage"] == "incomplete"
        assert manifest["counts"]["failed"] == 2 and manifest["counts"]["preserved"] == 1, manifest["counts"]

        # asked to ship anyway: the drawing is written, unchanged, and the manifest says failed
        summary = translate(src, out, Failing, ignore_translation_failures=True)
        assert summary["ok"] and out.is_file() and summary["delivery"] == "delivered", summary
        assert summary["labels"]["failed"] == 2 and summary["coverage"] == "incomplete", summary
    print("  [PASS] total translator failure: no output file, manifest 'aborted'; with "
          "ignore_translation_failures the unchanged drawing ships as delivered with 2 failed")


if __name__ == "__main__":
    import traceback
    tests = [test_total_translator_failure_delivers_nothing]
    failed = 0
    for fn in tests:
        try:
            fn()
        except Exception as e:
            failed += 1
            print(f"  [FAIL] {fn.__name__}: {e!r}"[:300])
            traceback.print_exc(limit=3)
    print(f"\ndelivery: {len(tests) - failed}/{len(tests)} passed.")
    sys.exit(1 if failed else 0)
