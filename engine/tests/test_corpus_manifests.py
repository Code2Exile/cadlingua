#!/usr/bin/env python3
"""Regression: every drawing of public_corpus keeps its expected per-label manifest.

Runs the real engine with the demo translator (no key, no network) over public_corpus/*.dxf,
ezdxf_mit/*.dxf and web/*.dxf and compares, label by label, with the manifest stored in
public_corpus/expected_manifests/: handle, container, entity type, original, final, state and
reason, plus the counts, the verdict and the result of the checks before delivery.

A change in what the engine does with any label of the corpus shows up here as a diff.
After a change that is meant, regenerate and review the diff:

    python engine/tests/test_corpus_manifests.py --update

Run:  python engine/tests/test_corpus_manifests.py
"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CORPUS = ROOT.parent / "public_corpus"
EXPECTED = CORPUS / "expected_manifests"
sys.path.insert(0, str(ROOT))

from cadlingua.demo import DemoTranslator  # noqa: E402
from cadlingua.engines.dxf_translator import DWGDXFTranslator  # noqa: E402

DRAWINGS = sorted([*CORPUS.glob("*.dxf"), *(CORPUS / "ezdxf_mit").glob("*.dxf"),
                   *(CORPUS / "web").glob("*.dxf")])


def _source_lang(path: Path) -> str:
    return "ES" if path.name.endswith("_es.dxf") else "EN"


def _expected_path(path: Path) -> Path:
    return EXPECTED / (path.relative_to(CORPUS).as_posix().replace("/", "__")[:-4] + ".json")


def _run(path: Path) -> dict:
    source = _source_lang(path)
    engine = DWGDXFTranslator({"deepl_api_key": "demo", "target_lang": "DE", "source_lang": source,
                               "use_glossaries": False, "disable_langdetect": True, "demo": True})
    engine.translator = DemoTranslator()
    with tempfile.TemporaryDirectory() as tmp:
        engine.translate_document(path, Path(tmp) / "out.dxf")
    manifest = engine.manifest
    # Everything that does not depend on where or when the test runs.
    return {
        "drawing": path.relative_to(CORPUS).as_posix(),
        "input_sha256": manifest["input"]["sha256"],
        "source_lang": source,
        "target_lang": manifest["target_lang"],
        "translator": "demo (labels marked, nothing translated)",
        "delivery": manifest["delivery"],
        "coverage": manifest["coverage"],
        "counts": manifest["counts"],
        "reasons": manifest["reasons"],
        "safety_labels": manifest["safety_labels"],
        "unreadable_entities": manifest["unreadable_entities"],
        "entities_scanned": manifest["entities_scanned"],
        "empty_text_entities": manifest["empty_text_entities"],
        "dimensions_without_override": manifest["dimensions_without_override"],
        "validation": {"status": manifest["validation"]["status"],
                       "checks": {c["id"]: c["passed"] for c in manifest["validation"]["checks"]}},
        "legacy_counters": {"translated_count": engine.translated_count,
                            "skipped_count": engine.skipped_count,
                            "failed_count": engine.failed_count, **engine.gap_counters},
        "labels": manifest["labels"],
    }


def _diff(got: dict, expected: dict) -> list[str]:
    lines = [f"{key}: got {got.get(key)!r}, expected {expected.get(key)!r}"
             for key in sorted(set(got) | set(expected))
             if key != "labels" and got.get(key) != expected.get(key)]
    got_labels = {(l["handle"], l["field"]): l for l in got["labels"]}
    exp_labels = {(l["handle"], l["field"]): l for l in expected.get("labels", [])}
    for key in sorted(set(got_labels) | set(exp_labels)):
        if got_labels.get(key) != exp_labels.get(key):
            lines.append(f"label {key}: got {got_labels.get(key)!r}, expected {exp_labels.get(key)!r}")
    return lines


def update() -> int:
    EXPECTED.mkdir(exist_ok=True)
    for path in DRAWINGS:
        target = _expected_path(path)
        target.write_text(json.dumps(_run(path), indent=2, ensure_ascii=False) + "\n",
                          encoding="utf-8", newline="\n")
        print(f"  wrote {target.relative_to(CORPUS.parent).as_posix()}")
    return 0


def test_every_corpus_drawing_matches_its_expected_manifest():
    assert len(DRAWINGS) == 12, [p.name for p in DRAWINGS]
    labels = 0
    for path in DRAWINGS:
        target = _expected_path(path)
        assert target.is_file(), f"no expected manifest for {path.name}: run with --update and review it"
        got, expected = _run(path), json.loads(target.read_text(encoding="utf-8"))
        problems = _diff(got, expected)
        assert not problems, f"{path.name}:\n    " + "\n    ".join(problems[:12])
        assert got["validation"]["status"] == "passed" and got["delivery"] == "delivered", path.name
        labels += len(got["labels"])
    stale = sorted(p.name for p in EXPECTED.glob("*.json")
                   if p not in {_expected_path(d) for d in DRAWINGS})
    assert not stale, f"expected manifests without a drawing: {stale}"
    print(f"  [PASS] {len(DRAWINGS)} corpus drawings, {labels} labels: each equal to its expected manifest")


def test_expected_manifests_never_claim_complete_with_a_gap():
    """Read the stored files themselves: no verdict "complete" next to a failed, unsupported or
    to-review label, and no label without a state."""
    seen = set()
    for path in DRAWINGS:
        expected = json.loads(_expected_path(path).read_text(encoding="utf-8"))
        counts = expected["counts"]
        gaps = counts["failed"] + counts["unsupported"] + counts["needs_review"]
        assert (expected["coverage"] == "complete") == (gaps == 0 and counts["total"] > 0), path.name
        assert sum(counts[s] for s in ("translated", "preserved", "failed", "unsupported",
                                       "needs_review")) == counts["total"] == len(expected["labels"])
        assert all(l["state"] and l["reason"] for l in expected["labels"]), path.name
        seen.add(expected["coverage"])
    assert {"complete", "needs_review", "incomplete"} <= seen, seen
    print(f"  [PASS] stored verdicts are consistent with their counts; corpus covers {sorted(seen)}")


if __name__ == "__main__":
    if "--update" in sys.argv:
        sys.exit(update())
    import traceback
    tests = [test_every_corpus_drawing_matches_its_expected_manifest,
             test_expected_manifests_never_claim_complete_with_a_gap]
    failed = 0
    for fn in tests:
        try:
            fn()
        except Exception as e:
            failed += 1
            print(f"  [FAIL] {fn.__name__}: {e}")
            traceback.print_exc(limit=2)
    print(f"\ncorpus-manifests: {len(tests) - failed}/{len(tests)} passed.")
    sys.exit(1 if failed else 0)
