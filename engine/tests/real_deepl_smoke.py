"""Light real DeepL smoke test on smallest corpus DXF.

Runs ONLY if DEEPL_API_KEY env or default_config has a key. Otherwise prints
SKIP and exits 0.

Validates: HTTP path to DeepL works, glossary ID resolution works, output DXF
is written + re-readable, and the 4 labels of demo_piece.dxf that the engine sends to DeepL (11 labels in
all; the count is the one demo mode measures, since the classification does not depend on the translator)
are translated with none failed. Cost well under $0.01.
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

import ezdxf

ROOT = Path(__file__).resolve().parents[1]
EXPECTED_TRANSLATED = 4
sys.path.insert(0, str(ROOT))

from cadlingua.runtime import (  # noqa: E402
    configure_logging,
    output_path_for,
    prepare_config,
    translate_file,
)


def read_api_key() -> str | None:
    env = os.environ.get("DEEPL_API_KEY", "").strip()
    if env:
        return env
    cfg_path = ROOT / "config" / "default_config.json"
    try:
        cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
        key = (cfg.get("deepl_api_key") or "").strip()
        return key or None
    except Exception:
        return None


def main() -> int:
    api_key = read_api_key()
    if not api_key:
        print("SKIP real_deepl_smoke: no DEEPL_API_KEY env nor default_config key.")
        return 0
    print("Real DeepL smoke: key found (not printed)")
    src = ROOT / "demo_corpus" / "demo_piece.dxf"
    if not src.exists():
        print(f"SKIP: corpus DXF not found at {src}")
        return 0

    configure_logging(verbose=False)
    cfg = prepare_config(
        api_key=api_key,
        source_lang="auto",
        target_lang="DE",
        use_glossaries=True,
        clear_proxy=True,
    )
    out_path = output_path_for(src, ROOT / "output" / "real_deepl_smoke", cfg["target_lang"])
    t0 = time.time()
    summary = translate_file(src, out_path, cfg)
    elapsed = time.time() - t0
    print(f"Translated in {elapsed:.1f}s")
    print(json.dumps(summary, indent=2, ensure_ascii=False))

    if not summary["ok"]:
        print("FAIL: engine reported not-ok")
        return 1
    # demo_piece.dxf has 11 labels; the engine sends 4 of them (measured in demo mode, which uses the same rules).
    if summary["translated_count"] < EXPECTED_TRANSLATED or summary["failed_count"] != 0:
        print(f"FAIL: expected >= {EXPECTED_TRANSLATED} translations and 0 failed on demo_piece.dxf, got "
              f"{summary['translated_count']} translated, {summary['failed_count']} failed")
        return 1
    # Re-read output to validate
    try:
        ezdxf.readfile(str(out_path))
    except Exception as exc:
        print(f"FAIL: output not readable: {exc}")
        return 1
    print(f"PASS: {summary['translated_count']} translations, output {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
