#!/usr/bin/env python3
"""The CLI writes the per-label manifest, reports labels by state, and fails loudly.

  - `<output>.manifest.json` by default, `--manifest PATH` when asked; the summary on stdout
    carries the counts by state, the verdict and the result of the checks, and no percentage;
  - a label that is not translated (to review, unsupported, failed) is announced on stderr even
    though the exit code is 0, so a kept label cannot go unnoticed;
  - when the checks before delivery reject the drawing: exit code 3, `ok` false, nothing under
    the requested name, and the manifest says which check and which entity.

Run:  python engine/tests/test_manifest_cli.py
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPO = ROOT.parent
sys.path.insert(0, str(ROOT))

PIECE = REPO / "public_corpus" / "demo_piece_es.dxf"


def _cli(*args: str) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if k != "DEEPL_API_KEY"}
    env.update(ENGINE_DEMO="1", PYTHONIOENCODING="utf-8")
    return subprocess.run([sys.executable, "-m", "cadlingua.cli", *args], cwd=ROOT, env=env,
                          capture_output=True, text=True, encoding="utf-8", timeout=120)


def test_manifest_is_written_next_to_the_output_by_default():
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "piece_DE.dxf"
        r = _cli(str(PIECE), "--target", "DE", "-o", str(out))
        assert r.returncode == 0, r.stderr[-400:]
        summary = json.loads(r.stdout)
        target = Path(tmp) / "piece_DE.dxf.manifest.json"
        assert summary["manifest"] == str(target) and target.is_file(), summary.get("manifest")
        manifest = json.loads(target.read_text(encoding="utf-8"))
        assert summary["labels"] == manifest["counts"] == {
            "translated": 1, "preserved": 4, "failed": 0, "unsupported": 0, "needs_review": 1, "total": 6}
        assert (summary["coverage"], summary["validation"], summary["delivery"]) == (
            "needs_review", "passed", "delivered"), summary
        assert not [k for k in summary if "completeness" in k.lower()], summary
        assert len(manifest["labels"]) == 6 and manifest["output"]["path"] == str(out)
        review = [l for l in manifest["labels"] if l["state"] == "needs_review"]
        assert [(l["entity_type"], l["reason"], l["final"]) for l in review] == [
            ("MTEXT", "stacked_tolerance_flattened", "[DE] AJUSTE H7/h6 mm")], review
        # exit 0, but the label to review is announced where a person sees it
        assert "WARNING: not every label was translated: 1 to review" in r.stderr, r.stderr[-300:]
    print("  [PASS] default <output>.manifest.json: 6 labels by state, verdict needs_review, warning on stderr")


def test_manifest_option_and_clean_run_without_warning():
    with tempfile.TemporaryDirectory() as tmp:
        target = Path(tmp) / "reports" / "leader.json"
        out = Path(tmp) / "leader_DE.dxf"
        r = _cli(str(REPO / "public_corpus" / "web" / "leader-2018.dxf"), "--target", "DE",
                 "-o", str(out), "--manifest", str(target))
        assert r.returncode == 0, r.stderr[-400:]
        summary = json.loads(r.stdout)
        assert summary["manifest"] == str(target) and target.is_file()
        assert not (Path(tmp) / "leader_DE.dxf.manifest.json").exists()
        assert summary["coverage"] == "complete" and summary["labels"]["total"] == 1, summary
        assert "WARNING" not in r.stderr, r.stderr[-300:]
    print("  [PASS] --manifest PATH is honoured; a complete drawing prints no warning")


def _main_in_process(argv, patch):
    """cli.main in this process with a stand-in engine or translator; returns (rc, stdout, stderr)."""
    from cadlingua import cli, demo, runtime
    saved = (runtime.DWGDXFTranslator, demo.DemoTranslator, os.environ.get("ENGINE_DEMO"))
    os.environ["ENGINE_DEMO"] = "1"
    stdout, stderr = io.StringIO(), io.StringIO()
    try:
        patch(runtime, demo)
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            rc = cli.main(argv)
    finally:
        runtime.DWGDXFTranslator, demo.DemoTranslator = saved[0], saved[1]
        if saved[2] is None:
            os.environ.pop("ENGINE_DEMO", None)
        else:
            os.environ["ENGINE_DEMO"] = saved[2]
    return rc, stdout.getvalue(), stderr.getvalue()


def test_rejected_delivery_exits_3_and_writes_no_output():
    def patch(runtime, demo):
        class BadSave(runtime.DWGDXFTranslator):
            def _save_document(self, doc, path):
                doc.modelspace().query("TEXT").first.dxf.text = "ANOTHER TEXT"
                super()._save_document(doc, path)
        runtime.DWGDXFTranslator = BadSave

    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "piece_DE.dxf"
        rc, stdout, stderr = _main_in_process(
            [str(PIECE), "--target", "DE", "-o", str(out), "--output-dir", tmp], patch)
        assert rc == 3, (rc, stderr[-300:])
        summary = json.loads(stdout)
        assert summary["ok"] is False and summary["output"] is None, summary
        assert summary["delivery"] == "rejected" and summary["validation"] == "failed", summary
        assert summary["violations"] == ["saved_file_matches"], summary["violations"]
        assert not out.exists(), "a rejected drawing was written under the requested name"
        assert Path(summary["rejected_output"]).name == "piece_DE.rejected.dxf"
        manifest = json.loads(Path(summary["manifest"]).read_text(encoding="utf-8"))
        assert manifest["delivery"] == "rejected" and manifest["output"] is None
        violation = manifest["validation"]["violations"][0]
        assert violation["check"] == "saved_file_matches" and violation["handle"], violation
        assert "ERROR: Translation rejected by the post-translation checks" in stderr, stderr[-300:]
    print("  [PASS] rejected delivery: exit 3, ok false, no file under the requested name, manifest says why")


def test_failed_label_is_announced():
    def patch(runtime, demo):
        class NumberChanger(demo.DemoTranslator):
            def translate_text(self, text, target_lang="DE", **kwargs):
                return demo.DemoResult(f"[{target_lang}] {text} 99")
        demo.DemoTranslator = NumberChanger

    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "piece_DE.dxf"
        rc, stdout, stderr = _main_in_process([str(PIECE), "--target", "DE", "-o", str(out)], patch)
        summary = json.loads(stdout)
        assert rc == 0 and summary["ok"] is True and out.is_file(), (rc, summary)
        assert summary["labels"]["failed"] == 2 == summary["failed_count"], summary
        assert summary["coverage"] == "incomplete", summary
        assert "WARNING: not every label was translated: 2 failed" in stderr, stderr[-300:]
    print("  [PASS] a translator that adds a number: 2 labels failed, drawing delivered, WARNING on stderr")


def test_a_target_deepl_would_refuse_stops_before_any_work():
    """`--target EN` (DeepL wants EN-GB or EN-US) used to start, send every label and fail with
    DeepL's error. It stops at once, with the words the web app uses."""
    cases = {"EN": "EN needs a region as a target language: use EN-GB or EN-US.",
             "pt": "PT needs a region as a target language: use PT-PT or PT-BR.",
             "german": "target_lang must be a language code such as DE, FR or EN-GB."}
    with tempfile.TemporaryDirectory() as tmp:
        for target, message in cases.items():
            out = Path(tmp) / f"out_{target}.dxf"
            r = _cli(str(PIECE), "--target", target, "-o", str(out))
            assert r.returncode == 1 and r.stdout.strip() == "", (target, r.returncode, r.stdout[:200])
            assert f"ERROR: {message}" in r.stderr, (target, r.stderr[-300:])
        assert list(Path(tmp).iterdir()) == [], "something was written for a refused target"
        ok = _cli(str(PIECE), "--target", "en-gb", "-o", str(Path(tmp) / "out.dxf"))
        assert ok.returncode == 0 and json.loads(ok.stdout)["target_lang"] == "EN-GB", ok.stderr[-300:]
    print("  [PASS] --target EN, pt, german: one ERROR line, exit 1, nothing written; en-gb works")


def test_the_target_is_normalised_before_it_is_checked_and_used():
    """`--target " de "` passed the check (which looked at a trimmed copy) and went on with its
    spaces: into the output file name, the manifest and the call to DeepL. And `es-419`, a target
    DeepL has, was refused because the pattern took letters only as a region."""
    with tempfile.TemporaryDirectory() as tmp:
        for given, expected in ((" de ", "DE"), ("es-419", "ES-419"), ("zh-hans", "ZH-HANS")):
            folder = Path(tmp) / expected
            r = _cli(str(PIECE), "--target", given, "--output-dir", str(folder))
            assert r.returncode == 0, (given, r.returncode, r.stderr[-300:])
            summary = json.loads(r.stdout)
            assert summary["target_lang"] == expected, (given, summary["target_lang"])
            names = sorted(p.name for p in folder.iterdir())
            assert names == [f"demo_piece_es_{expected}.dxf", f"demo_piece_es_{expected}.dxf.manifest.json"], names
            manifest = json.loads(Path(summary["manifest"]).read_text(encoding="utf-8"))
            assert manifest["target_lang"] == expected
        for bad in ("es-41", "e-419", "es-4199", "de de"):
            r = _cli(str(PIECE), "--target", bad, "--output-dir", str(Path(tmp) / "bad"))
            assert r.returncode == 1 and "target_lang must be a language code" in r.stderr, (bad, r.returncode)
        assert not (Path(tmp) / "bad").exists()
    print("  [PASS] --target ' de ' -> DE, es-419 -> ES-419, zh-hans -> ZH-HANS in the summary, the manifest "
          "and the file name; es-41, e-419, es-4199 and 'de de' are refused")


def test_require_complete_fails_an_unattended_run_that_is_not_complete():
    with tempfile.TemporaryDirectory() as tmp:
        # demo_piece_es has a label to review (a flattened stacked tolerance)
        out = Path(tmp) / "piece_DE.dxf"
        r = _cli(str(PIECE), "--target", "DE", "-o", str(out), "--require-complete")
        summary = json.loads(r.stdout)
        assert r.returncode == 4 and summary["ok"] is True and out.is_file(), (r.returncode, r.stderr[-300:])
        assert "ERROR: --require-complete: the drawing was delivered but is not complete (coverage needs_review" in r.stderr
        # without the flag the same run exits 0
        assert _cli(str(PIECE), "--target", "DE", "-o", str(Path(tmp) / "again_DE.dxf")).returncode == 0
        # a drawing whose labels are all translated passes with the flag
        leader = REPO / "public_corpus" / "web" / "leader-2018.dxf"
        ok = _cli(str(leader), "--target", "DE", "-o", str(Path(tmp) / "leader_DE.dxf"), "--require-complete")
        assert ok.returncode == 0 and json.loads(ok.stdout)["coverage"] == "complete", ok.stderr[-300:]
    print("  [PASS] --require-complete: exit 4 when a label is to review (drawing still delivered), "
          "exit 0 when coverage is complete; without the flag exit 0")


if __name__ == "__main__":
    import traceback
    tests = [test_a_target_deepl_would_refuse_stops_before_any_work,
             test_the_target_is_normalised_before_it_is_checked_and_used,
             test_require_complete_fails_an_unattended_run_that_is_not_complete,
             test_manifest_is_written_next_to_the_output_by_default,
             test_manifest_option_and_clean_run_without_warning,
             test_rejected_delivery_exits_3_and_writes_no_output, test_failed_label_is_announced]
    failed = 0
    for fn in tests:
        try:
            fn()
        except Exception as e:
            failed += 1
            print(f"  [FAIL] {fn.__name__}: {e}")
            traceback.print_exc(limit=3)
    print(f"\nmanifest-cli: {len(tests) - failed}/{len(tests)} passed.")
    sys.exit(1 if failed else 0)
