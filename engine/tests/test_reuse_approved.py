"""`--reuse`: a new revision takes what a person approved in the one before. No key, no network."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import ezdxf
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cadlingua import cli, demo, review  # noqa: E402

BEFORE = ["CHAPA DE ACERO", "TUBO SOLDADO", "PELIGRO ALTA TENSION", "EJE", "R5"]


@pytest.fixture
def run(tmp_path, monkeypatch, capsys):
    """run(name, texts, *options) -> (exit code, {text: label}, texts sent)."""
    sent = []

    class Translator(demo.DemoTranslator):
        def translate_text(self, text, **kwargs):
            sent.append(text)
            return super().translate_text(text, **kwargs)

    monkeypatch.setattr(demo, "DemoTranslator", Translator)
    monkeypatch.setenv("ENGINE_DEMO", "1")

    def _run(name, texts, *options, target="DE"):
        sent.clear()
        doc = ezdxf.new("R2018")
        for i, text in enumerate(texts):
            if text.startswith("{"):
                doc.modelspace().add_mtext(text, dxfattribs={"char_height": 2.5, "width": 20, "insert": (0, 10 * i)})
            else:
                doc.modelspace().add_text(text).set_placement((0, 10 * i))
        doc.saveas(tmp_path / f"{name}.dxf")
        out = tmp_path / f"{name}_out.dxf"
        code = cli.main([str(tmp_path / f"{name}.dxf"), "--target", target, "-o", str(out), *map(str, options)])
        path = Path(f"{out}.manifest.json")
        if not path.exists():
            return code, None, list(sent)
        manifest = json.loads(path.read_text(encoding="utf-8"))
        manifest["demo"] = False                    # the stand-in plays the part of DeepL
        path.write_text(json.dumps(manifest), encoding="utf-8")
        return code, {label["original"]: label for label in manifest["labels"]}, list(sent)
    _run.manifest = lambda name: tmp_path / f"{name}_out.dxf.manifest.json"
    return _run


def _handle(labels, text):
    return labels[text]["handle"]


def test_a_new_revision_sends_only_what_is_new(run):
    _, first, _ = run("rev1", BEFORE)
    path = str(run.manifest("rev1"))
    assert review.main(["approve", path, "--label", _handle(first, "CHAPA DE ACERO"), "--text", "Stahlblech", "--by", "IF"]) == 0
    assert review.main(["approve", path, "--label", _handle(first, "EJE"), "--text", "Welle"]) == 0
    assert review.main(["approve", path, "--label", _handle(first, "PELIGRO ALTA TENSION")]) == 0

    code, second, sent = run("rev2", [*BEFORE, "BRIDA CIEGA", "  CHAPA DE ACERO "], "--reuse", path)
    assert code == 0 and sorted(sent) == ["BRIDA CIEGA", "TUBO SOLDADO"]
    got = {text: (label["state"], label["reason"], label["final"]) for text, label in second.items()}
    assert got == {
        "CHAPA DE ACERO": ("translated", "approved", "Stahlblech"),
        "  CHAPA DE ACERO ": ("translated", "approved", "  Stahlblech "),
        "EJE": ("translated", "approved", "Welle"),
        "PELIGRO ALTA TENSION": ("translated", "approved", "[DE] PELIGRO ALTA TENSION"),
        "TUBO SOLDADO": ("translated", "translated", "[DE] TUBO SOLDADO"),
        "BRIDA CIEGA": ("translated", "translated", "[DE] BRIDA CIEGA"),
        "R5": ("preserved", second["R5"]["reason"], "R5")}
    assert second["CHAPA DE ACERO"]["approved"]["by"] == "IF" and "approved" not in second["TUBO SOLDADO"]

    _, _, sent = run("rev3", BEFORE, "--reuse", run.manifest("rev2"))       # the marks travelled on
    assert sent == ["TUBO SOLDADO"]


def test_format_stays_and_an_approved_text_is_not_abbreviated(run):
    bold = r"{\fArial|b1;TAPA DE REGISTRO}"
    _, first, _ = run("rev1", [bold])
    path = str(run.manifest("rev1"))
    long = "Revisionsdeckel aus Edelstahl mit Dichtung und Sicherheitsschrauben"
    assert review.main(["approve", path, "--label", _handle(first, bold), "--text", long]) == 0
    _, second, sent = run("rev2", [bold], "--reuse", path)
    assert sent == [] and second[bold]["final"] == rf"{{\fArial|b1;{long}}}"


def test_a_text_approved_as_it_is_stays_and_is_settled(run):
    _, first, _ = run("rev1", ["ACME BOMBAS"])
    path = str(run.manifest("rev1"))
    assert review.main(["approve", path, "--label", _handle(first, "ACME BOMBAS"), "--text", "ACME BOMBAS"]) == 0
    code, second, sent = run("rev2", ["ACME BOMBAS"], "--reuse", path, "--require-complete")
    label = second["ACME BOMBAS"]
    assert (code, sent, label["state"], label["reason"]) == (0, [], "preserved", "approved")


def test_what_cannot_be_reused_stops_the_run(run, capsys):
    _, first, _ = run("rev1", BEFORE)
    path = str(run.manifest("rev1"))
    assert run("a", BEFORE, "--reuse", path)[:2] == (1, None) and "no approved labels" in capsys.readouterr().err
    review.main(["approve", path, "--all"])
    assert run("b", BEFORE, "--reuse", path, target="FR")[:2] == (1, None)
    assert "are in DE and this run is into FR" in capsys.readouterr().err
