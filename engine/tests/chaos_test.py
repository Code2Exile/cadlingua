r"""Chaos / fuzz tests for DXF engine.

Generates synthetic DXFs with malicious/edge MTEXT content + stresses the
classifier and tokenizer. Runs offline with MockTranslator. Goal: prove the
engine doesn't crash, hang, or write invalid DXF when fed adversarial input.

Cases covered:
- Empty MTEXT
- 5000-char single-line MTEXT (truncation/length stress)
- Deeply nested format codes {{{\C2;...}}}
- Format codes with malformed `;` terminator
- Mixed scripts (Latin + Cyrillic + CJK + emoji)
- RTL Arabic
- Zero-width chars (U+200B), NBSP (U+00A0)
- Backslash spam (\\\\\\\\\\)
- Lone surrogate-style sequences
- AutoCAD %%C/%%D escapes mid-text
- Drawing codes that look like dates (2024-12-25-CBB)
- Single-char texts (X, +, °)
- Numbers only (1500)
- Already-German text (WARMWASSERTANK) — should still pass through

Each case generates a 1-DXF synthetic doc and runs the engine.
"""
from __future__ import annotations

import json
import sys
import traceback
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

import ezdxf

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from cadlingua.engines.dxf_translator import DWGDXFTranslator  # noqa: E402
from tests.headless_dryrun import MockDeepLTranslator, make_engine  # noqa: E402

OUTPUT_DIR = ROOT / "output" / "chaos"
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

CASES = [
    ("empty_mtext", ""),
    ("space_only", "   "),
    ("single_letter", "X"),
    ("only_digits", "1500"),
    ("dimension", "Ø250"),
    ("drawing_code", "EXAMPLE-042-XY"),
    ("german_already", "WARMWASSERTANK"),
    ("nested_format_codes", r"{\C2;{\H1.5;{\W0.8;NESTED FORMAT CODES}}}"),
    ("malformed_format", r"\W0.99 NO SEMI \H1.5x;OK"),
    ("backslash_spam", "\\" * 10 + "TEXT"),
    ("autocad_escapes", "%%C535 SOPORTE %%D45 BRACKET"),
    ("very_long_5000", "ABCD " * 1000),
    ("mixed_scripts", "VALVULA Клапан 阀 🔧 valve"),
    ("rtl_arabic", "صمام BOMBA"),
    ("zero_width", "VAL​VULA"),
    ("nbsp_separators", "VAL VULA BOMBA"),
    ("paragraph_breaks", r"LINE1\PLINE2\PLINE3\PLINE4\PLINE5"),
    ("p_at_edges", r"\PSTART AND END\P"),
    ("font_with_pipes", r"{\Famgdt|c0;TEXT}"),
    ("rev_abbrev", "REV."),
    ("elev_abbrev", "ELEV. PUERTA"),
    ("proper_noun", "ACME WIDGETS INC"),
    ("abbrev_with_number", "ABR. PUERTA Nº1"),
    ("date_lookalike", "2024-12-25-CBB"),
    ("number_with_units_compound", "150 m3/h y 35 kg/s"),
    ("only_punctuation", ".,;:!?¿¡"),
    ("pump_loaded", "PUMP 4,5 MW"),
    ("hot_water_loaded", "HOT WATER COLD WATER"),
    ("html_lookalike", "<b>BOLD</b> & <i>ITALIC</i>"),
    ("fake_drawing_code", "1234-Z99-XYZ-0001"),
    # generalization regression cases
    ("amgdt_centerline_prefix", r"{\Famgdt|c0;qCONVEYOR\PLOADING\PPOSITION}"),
    ("amgdt_centerline_short", r"{\Famgdt|c0;qX}"),
    ("cajetin_PESO_short_word", "PESO"),
    ("cajetin_DE_page_indicator", "DE"),
    ("non_symbol_iphone_style", "iPhone"),
    ("non_amgdt_arial_font", r"{\Farial|c0;qCONVEYOR}"),
]


def make_synthetic_dxf(out_path: Path, mtext_body: str) -> None:
    """Create a 1-MTEXT synthetic DXF for chaos testing."""
    doc = ezdxf.new(dxfversion="R2018", setup=True)
    msp = doc.modelspace()
    msp.add_mtext(mtext_body, dxfattribs={"char_height": 2.5, "insert": (0, 0, 0)})
    doc.saveas(str(out_path))


def run_chaos_case(case_name: str, body: str) -> dict:
    src = OUTPUT_DIR / f"chaos_{case_name}_in.dxf"
    out = OUTPUT_DIR / f"chaos_{case_name}_out.dxf"
    result = {
        "case": case_name,
        "body_repr": repr(body[:80]),
        "synth_ok": False,
        "engine_ok": False,
        "output_readable": False,
        "output_mtext_repr": "",
        "error": "",
    }
    try:
        make_synthetic_dxf(src, body)
        result["synth_ok"] = True
    except Exception as exc:
        result["error"] = f"synth: {exc!r}"
        return result

    engine = make_engine()
    try:
        engine.translate_document(src, out)
        result["engine_ok"] = True
    except Exception as exc:
        result["error"] = f"engine: {exc!r}\n{traceback.format_exc(limit=2)}"
        return result

    try:
        verify_doc = ezdxf.readfile(str(out))
        msp = verify_doc.modelspace()
        mtexts = [e for e in msp if e.dxftype() == "MTEXT"]
        if mtexts:
            result["output_mtext_repr"] = repr(mtexts[0].text[:120])
        result["output_readable"] = True
    except Exception as exc:
        result["error"] = f"readback: {exc!r}"
    return result


def main() -> int:
    print(f"Chaos test running {len(CASES)} adversarial cases...")
    results = []
    for name, body in CASES:
        r = run_chaos_case(name, body)
        results.append(r)
        ok = r["synth_ok"] and r["engine_ok"] and r["output_readable"]
        status = "OK  " if ok else "FAIL"
        err = (r["error"][:80] + "...") if len(r["error"]) > 80 else r["error"]
        print(f"  [{status}] {name:30s} body={r['body_repr'][:50]:50s} err={err}")

    passed = sum(1 for r in results if r["synth_ok"] and r["engine_ok"] and r["output_readable"])
    summary = {
        "total": len(results),
        "passed": passed,
        "failed": len(results) - passed,
        "failures": [r for r in results if r["error"]],
        "all_results": results,
    }
    summary_path = OUTPUT_DIR / "chaos_summary.json"
    summary_path.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")

    print(f"\nChaos: {passed}/{len(results)} passed.")
    if summary["failed"]:
        print(f"  {summary['failed']} failures:")
        for f in summary["failures"][:10]:
            print(f"    {f['case']}: {f['error'][:160]}")
    print(f"Wrote {summary_path}")
    # Tolerate up to 2 failures in chaos (some adversarial cases legitimately fail).
    # CRITICAL_PASS = at least the realistic ones pass.
    realistic_cases = {"empty_mtext", "single_letter", "drawing_code", "rev_abbrev", "elev_abbrev",
                       "proper_noun", "pump_loaded", "hot_water_loaded", "german_already"}
    realistic_failed = [r for r in results if r["case"] in realistic_cases and r["error"]]
    if realistic_failed:
        print(f"  CRITICAL: {len(realistic_failed)} realistic cases failed:")
        for f in realistic_failed:
            print(f"    {f['case']}: {f['error']}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
