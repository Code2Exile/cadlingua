#!/usr/bin/env python3
"""What is on disk after a run matches what the manifest and the summary say.

  - When the translator fails for every label, nothing is written under the requested name and
    the manifest says `aborted`. It used to leave the untranslated drawing there, next to a
    manifest that said `delivered`.
  - The original is never overwritten: an output path that is the input drawing is refused before
    anything is read or written, however the path is spelled. The input hash in the manifest is
    the one taken before the run.

Runs the real engine with stand-in translators (no key, no network).

Run:  python engine/tests/test_delivery.py
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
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


def translate(src: Path, out: Path, translator_class=None, manifest_path=None, **config):
    """runtime.translate_file (what the CLI calls) with a stand-in translator class."""
    saved = demo.DemoTranslator
    if translator_class is not None:
        demo.DemoTranslator = translator_class
    try:
        return runtime.translate_file(src, out, {**CONFIG, **config}, manifest_path=manifest_path)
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


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_the_original_is_never_overwritten():
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "plan.dxf"
        drawing(src)
        before = _sha(src)
        spellings = [src, Path(tmp) / "sub" / ".." / "plan.dxf", Path(str(src).upper()) if os.name == "nt" else src]
        (Path(tmp) / "sub").mkdir()
        for out in spellings:
            try:
                translate(src, out)
                raise AssertionError(f"output == input was accepted ({out})")
            except ValueError as exc:
                assert "does not overwrite the original" in str(exc), str(exc)
            assert _sha(src) == before, f"the original changed ({out})"
        assert sorted(p.name for p in Path(tmp).iterdir()) == ["plan.dxf", "sub"], list(Path(tmp).iterdir())

        # the same through the command line: one ERROR line, exit code 1, original intact
        env = {k: v for k, v in os.environ.items() if k != "DEEPL_API_KEY"}
        env.update(ENGINE_DEMO="1", PYTHONIOENCODING="utf-8")
        r = subprocess.run([sys.executable, "-m", "cadlingua.cli", str(src), "--target", "DE", "-o", str(src)],
                           cwd=ROOT, env=env, capture_output=True, text=True, encoding="utf-8", timeout=120)
        assert r.returncode == 1 and "ERROR: The output path is the input drawing itself" in r.stderr, (r.returncode, r.stderr[-300:])
        assert r.stdout.strip() == "" and _sha(src) == before

        # a normal run: the manifest carries the hash the input had before the run
        out = Path(tmp) / "plan_DE.dxf"
        summary = translate(src, out)
        manifest = json.loads(Path(summary["manifest"]).read_text(encoding="utf-8"))
        assert manifest["input"]["sha256"] == before == _sha(src), manifest["input"]
        assert manifest["output"]["sha256"] == _sha(out) != before
    print("  [PASS] output path == input drawing (3 spellings, engine and CLI): refused, original intact; "
          "the manifest's input hash is the one from before the run")


def test_the_manifest_never_replaces_a_drawing():
    """`--manifest plan.dxf` wrote the JSON manifest over the original drawing and exited 0."""
    with tempfile.TemporaryDirectory() as tmp:
        src, out = Path(tmp) / "plan.dxf", Path(tmp) / "plan_DE.dxf"
        drawing(src)
        before = _sha(src)
        env = {k: v for k, v in os.environ.items() if k != "DEEPL_API_KEY"}
        env.update(ENGINE_DEMO="1", PYTHONIOENCODING="utf-8")

        def cli(*args):
            return subprocess.run([sys.executable, "-m", "cadlingua.cli", str(src), "--target", "DE", *args],
                                  cwd=ROOT, env=env, capture_output=True, text=True, encoding="utf-8", timeout=120)

        # the manifest on the input drawing, spelled two ways
        for manifest in (src, Path(tmp) / "sub" / ".." / "plan.dxf"):
            (Path(tmp) / "sub").mkdir(exist_ok=True)
            r = cli("-o", str(out), "--manifest", str(manifest))
            assert r.returncode == 1 and r.stdout.strip() == "", (r.returncode, r.stdout[:200])
            assert "ERROR: The manifest path is the input drawing itself" in r.stderr, r.stderr[-300:]
            assert _sha(src) == before, "the original drawing was replaced by the manifest"
            assert not out.exists(), "the drawing was translated although the run was refused"

        # the manifest on the output drawing
        r = cli("-o", str(out), "--manifest", str(out))
        assert r.returncode == 1 and "ERROR: The manifest path is the output drawing itself" in r.stderr, r.stderr[-300:]
        assert not out.exists() and _sha(src) == before

        # and through the function the CLI calls
        try:
            translate(src, out, manifest_path=src)
            raise AssertionError("translate_file accepted the input drawing as manifest path")
        except ValueError as exc:
            assert "does not overwrite a drawing" in str(exc), str(exc)
        assert _sha(src) == before

        # a manifest elsewhere still works
        r = cli("-o", str(out), "--manifest", str(Path(tmp) / "plan.report.json"))
        assert r.returncode == 0 and out.is_file() and (Path(tmp) / "plan.report.json").is_file(), r.stderr[-300:]
        assert ezdxf.readfile(str(src)) and _sha(src) == before
    print("  [PASS] --manifest on the input drawing (2 spellings) or on the output drawing: refused before "
          "the drawing is read, exit 1, original intact; a manifest elsewhere works")


def test_the_manifest_never_replaces_another_drawing():
    """`--manifest other.dxf` replaced a drawing that was neither the input nor the output with the
    JSON manifest and exited 0. A drawing extension is refused; a .json file can still be reused."""
    with tempfile.TemporaryDirectory() as tmp:
        src, out = Path(tmp) / "plan.dxf", Path(tmp) / "plan_DE.dxf"
        drawing(src)
        others = []
        for name in ("other.dxf", "OTHER2.DWG"):
            other = Path(tmp) / name
            other.write_bytes(src.read_bytes())
            others.append((other, _sha(other)))
        env = {k: v for k, v in os.environ.items() if k != "DEEPL_API_KEY"}
        env.update(ENGINE_DEMO="1", PYTHONIOENCODING="utf-8")

        def cli(*args):
            return subprocess.run([sys.executable, "-m", "cadlingua.cli", str(src), "--target", "DE", *args],
                                  cwd=ROOT, env=env, capture_output=True, text=True, encoding="utf-8", timeout=120)

        for other, sha in others + [(Path(tmp) / "not_yet.dxf", None)]:
            r = cli("-o", str(out), "--manifest", str(other))
            assert r.returncode == 1 and r.stdout.strip() == "", (other.name, r.returncode, r.stdout[:200])
            assert "has a drawing extension" in r.stderr, r.stderr[-300:]
            assert not out.exists(), "the drawing was translated although the run was refused"
            if sha is None:
                assert not other.exists(), "a manifest was written under a drawing name"
            else:
                assert _sha(other) == sha, f"{other.name} was replaced by the manifest"

        # an existing JSON manifest from an earlier run can still be overwritten
        report = Path(tmp) / "plan.report.json"
        report.write_text("{}", encoding="utf-8")
        r = cli("-o", str(out), "--manifest", str(report))
        assert r.returncode == 0 and out.is_file(), r.stderr[-300:]
        assert json.loads(report.read_text(encoding="utf-8")).get("labels"), "the manifest was not written"
    print("  [PASS] --manifest with a .dxf or .dwg name (existing or not, any case) is refused, exit 1, "
          "the other drawing intact; an existing .json is overwritten")


if __name__ == "__main__":
    import traceback
    tests = [test_total_translator_failure_delivers_nothing, test_the_original_is_never_overwritten,
             test_the_manifest_never_replaces_a_drawing, test_the_manifest_never_replaces_another_drawing]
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
