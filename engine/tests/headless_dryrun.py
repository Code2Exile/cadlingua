"""Headless dryrun: exercise the engine on the demo + public DXFs WITHOUT calling DeepL.

Replaces DeepL with MockTranslator returning "[<TGT>] {text}" so we verify:
- Engine loads each DXF without exceptions
- _translate_dxf walks layouts/blocks/dimensions without crashes
- Output DXF is valid (re-readable by ezdxf.readfile)
- translated_count + skipped_count are reasonable

Exit 0 if every DXF passes. Non-zero on any failure.
"""
from __future__ import annotations

import json
import sys
import time
from dataclasses import dataclass
from pathlib import Path

import ezdxf

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT.parent))

from cadlingua.engines.dxf_translator import DWGDXFTranslator  # noqa: E402
from cadlingua.telemetry import scan_doc  # noqa: E402

CORPUS_DIRS = [ROOT / "demo_corpus", ROOT.parent / "public_corpus"]
OUTPUT_DIR = ROOT / "output" / "headless_dryrun"
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

# Files in public_corpus/web whose only text sits in blocks the engine leaves alone and counts as a gap.
NO_TRANSLATABLE_TEXT = {
    "table-2018.dxf": "AutoCAD table: cells live in a *T block",
    "omd-plan-2018.dxf": "floor plan: dimension text lives in *D blocks",
}

DXFS = sorted(p for d in CORPUS_DIRS for p in d.rglob("*.dxf"))


class _MockResult:
    def __init__(self, text: str) -> None:
        self.text = text


class MockDeepLTranslator:
    """Returns '[<target>] {text}' instead of calling DeepL."""

    def __init__(self) -> None:
        self.calls = 0

    def translate_text(self, text, target_lang="DE", **kwargs):
        self.calls += 1
        prefix = f"[{target_lang}]"
        if isinstance(text, list):
            return [_MockResult(f"{prefix} {t}") for t in text]
        return _MockResult(f"{prefix} {text}")

    # API surface compatibility (unused in dryrun)
    def list_glossaries(self):
        return []

    def create_glossary(self, *args, **kwargs):
        raise RuntimeError("mock: glossary creation not supported in dryrun")


@dataclass
class DryrunResult:
    name: str
    ok: bool
    translated: int
    skipped: int
    elapsed_s: float
    output_readable: bool
    error: str = ""


def make_engine(target_lang: str = "DE") -> DWGDXFTranslator:
    cfg = {
        "target_lang": target_lang,
        "deepl_api_key": "MOCK_KEY",
        "use_glossaries": False,
        "disable_langdetect": False,
        "glossary_ids": {},
        # Example domain pack: shows how per-company tuning is layered on the neutral engine.
        "domain_pack": str(Path(__file__).resolve().parents[1] / "domains" / "example_industrial.json"),
    }
    engine = DWGDXFTranslator.__new__(DWGDXFTranslator)
    engine.config = cfg
    engine.translator = MockDeepLTranslator()
    engine.translated_count = 0
    engine.skipped_count = 0
    engine._processed_dimension_handles = set()
    engine.oda_path = None  # never used in DXF dryrun
    return engine


def run_one(src: Path) -> DryrunResult:
    dxf_name = src.name
    if not src.exists():
        return DryrunResult(dxf_name, False, 0, 0, 0.0, False, f"corpus file missing: {src}")
    out = OUTPUT_DIR / dxf_name.replace(".dxf", "_DE_dryrun.dxf")
    engine = make_engine()
    t0 = time.time()
    try:
        engine.translate_document(src, out)
    except Exception as exc:
        return DryrunResult(dxf_name, False, engine.translated_count, engine.skipped_count,
                            time.time() - t0, False, f"engine raised: {exc!r}")
    elapsed = time.time() - t0
    # Verify output is re-readable
    output_readable = False
    try:
        if out.exists():
            ezdxf.readfile(str(out))
            output_readable = True
    except Exception as exc:
        return DryrunResult(dxf_name, False, engine.translated_count, engine.skipped_count,
                            elapsed, False, f"output unreadable: {exc!r}")
    # Synthetic files have known translatable text, so they must yield translations.
    # Third-party ezdxf examples keep their text in anonymous blocks (tables, dimensions),
    # a documented engine limitation: for them we only require no crash + readable output.
    third_party = "ezdxf_mit" in src.parts
    if dxf_name in NO_TRANSLATABLE_TEXT:
        # Declared: its text is only in `*T` / `*D` blocks, so 0 translations is the right answer.
        # Stay honest about it: it must translate nothing AND still report the text as a gap.
        gaps = scan_doc(src)["anonymous_block_text_count"]
        ok = output_readable and engine.translated_count == 0 and gaps > 0
        return DryrunResult(dxf_name, ok, engine.translated_count, engine.skipped_count, elapsed,
                            output_readable,
                            "" if ok else f"declared no-text file: expected 0 translations and gaps > 0, "
                                          f"got {engine.translated_count} and {gaps} ({NO_TRANSLATABLE_TEXT[dxf_name]})")
    ok = output_readable and (engine.translated_count > 0 or third_party)
    return DryrunResult(dxf_name, ok, engine.translated_count, engine.skipped_count, elapsed,
                        output_readable, "" if ok else "no translations or output unreadable")


def main() -> int:
    print(f"Headless dryrun on {len(DXFS)} DXFs (no DeepL).")
    print("Corpus: " + ", ".join(str(d) for d in CORPUS_DIRS))
    results: list[DryrunResult] = []
    for path in DXFS:
        print(f"  [{path.name}] running...", flush=True)
        r = run_one(path)
        results.append(r)
        status = "OK " if r.ok else "FAIL"
        print(f"    -> {status}  trans={r.translated:4d}  skip={r.skipped:4d}  "
              f"out_readable={r.output_readable}  elapsed={r.elapsed_s:.1f}s  err={r.error}")

    summary = {
        "total": len(results),
        "passed": sum(1 for r in results if r.ok),
        "failed": sum(1 for r in results if not r.ok),
        "translations_total": sum(r.translated for r in results),
        "skipped_total": sum(r.skipped for r in results),
        "elapsed_total_s": round(sum(r.elapsed_s for r in results), 1),
        "details": [vars(r) for r in results],
    }
    summary_path = OUTPUT_DIR / "headless_dryrun_summary.json"
    summary_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(f"\nSummary: {summary['passed']}/{summary['total']} passed, "
          f"{summary['translations_total']} mock-translations, "
          f"{summary['elapsed_total_s']}s total")
    print(f"Wrote {summary_path}")
    return 0 if summary["failed"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
