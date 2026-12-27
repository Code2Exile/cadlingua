"""`--context`: the nearest labels travel with each one, and nothing else of the drawing does."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import ezdxf
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cadlingua import cli, demo, runtime  # noqa: E402


@pytest.fixture
def calls(monkeypatch):
    """{text sent: its context} of every call to the translator."""
    seen = {}

    class Translator(demo.DemoTranslator):
        def translate_text(self, text, target_lang="DE", **kwargs):
            seen[text] = kwargs.get("context")
            return super().translate_text(text, target_lang=target_lang, **kwargs)

    monkeypatch.setattr(demo, "DemoTranslator", Translator)
    return seen


def _drawing(path, *labels, block=()):
    doc = ezdxf.new("R2018", units=4)
    for text, x in labels:
        doc.modelspace().add_text(text).set_placement((x, 0))
    for text, x in block:
        (doc.blocks.get("DETALLE") or doc.blocks.new("DETALLE")).add_text(text).set_placement((x, 0))
    doc.saveas(path)
    return path


def _translate(path, **config):
    base = {"deepl_api_key": "x", "source_lang": "ES", "target_lang": "DE", "use_glossaries": False, "demo": True}
    summary = runtime.translate_file(path, path.with_name("out.dxf"), {**base, **config})
    return json.loads(Path(summary["manifest"]).read_text(encoding="utf-8"))


LABELS = (("PLANTA PRIMERA", 0), ("TUBERÍA", 30), ("BOMBA", 10), ("R5", 1), ("PLANTA PRIMERA", 2))


def test_off_by_default(tmp_path, calls):
    manifest = _translate(_drawing(tmp_path / "p.dxf", *LABELS))
    assert calls and set(calls.values()) == {None}
    assert "deepl_context" not in manifest


def test_nearest_first_without_itself_codes_or_other_blocks(tmp_path, calls):
    manifest = _translate(_drawing(tmp_path / "p.dxf", *LABELS, block=[("VÁLVULA", 0), ("SOPORTE", 5)]), deepl_context=True)
    assert manifest["deepl_context"] is True
    assert calls["PLANTA PRIMERA"] == "BOMBA\nTUBERÍA"
    assert calls["TUBERÍA"] == "BOMBA\nPLANTA PRIMERA"
    assert calls["VÁLVULA"] == "SOPORTE"
    # What the option promises: no text travels as context that was not sent to be translated.
    assert {line for context in calls.values() for line in (context or "").split("\n") if line} <= set(calls)
    assert not any("R5" in (context or "") for context in calls.values())


def test_originals_are_the_context_not_what_was_just_translated(tmp_path, calls):
    _translate(_drawing(tmp_path / "p.dxf", *LABELS), deepl_context=True)
    assert not any("[DE]" in (context or "") for context in calls.values())


def test_limits_and_a_label_alone(tmp_path, calls):
    many = [(f"TUBERÍA {'ABCDEFGHIJKLMNOPQRST'[n]}LARGA", n) for n in range(20)]
    _translate(_drawing(tmp_path / "many.dxf", *many), deepl_context=True)
    assert max(len(context.split("\n")) for context in calls.values()) == 8
    calls.clear()
    _translate(_drawing(tmp_path / "long.dxf", ("BOMBA", 0), ("TUBERÍA DE ACERO " * 40, 1), ("SOPORTE", 2)), deepl_context=True)
    assert calls["BOMBA"] == "SOPORTE", "a very long note does not fit and does not block the next one"
    calls.clear()
    _translate(_drawing(tmp_path / "one.dxf", ("BOMBA", 0)), deepl_context=True)
    assert calls == {"BOMBA": None}


def test_the_other_language_of_a_bilingual_drawing_is_not_context(tmp_path, calls):
    _translate(_drawing(tmp_path / "p.dxf", ("TUBERÍA DE LA BOMBA", 0), ("SUPPORT OF THE PUMP", 1), ("CHAPA DE LA TAPA", 2)),
               deepl_context=True)
    assert calls["TUBERÍA DE LA BOMBA"] == "CHAPA DE LA TAPA"


def test_command_and_config_file(tmp_path, calls, monkeypatch):
    monkeypatch.setenv("ENGINE_DEMO", "1")
    path, config = _drawing(tmp_path / "p.dxf", *LABELS), tmp_path / "config.json"
    out = ["-o", str(tmp_path / "o.dxf"), "--config", str(config)]
    config.write_text("{}", encoding="utf-8")
    assert cli.main([str(path), *out]) == 0 and set(calls.values()) == {None}
    assert cli.main([str(path), *out, "--context"]) == 0 and calls["TUBERÍA"]
    calls.clear()
    config.write_text('{"deepl_context": true}', encoding="utf-8")
    assert cli.main([str(path), *out]) == 0 and calls["TUBERÍA"], "without the flag the config file decides"


def test_the_installed_deepl_library_takes_it():
    import inspect

    from cadlingua.deepl_client import _CLIENT_CLS
    assert "context" in inspect.signature(_CLIENT_CLS.translate_text).parameters


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))
