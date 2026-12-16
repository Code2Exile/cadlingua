"""Personal settings live in a git-ignored JSON config, and they must actually apply.

1. The CLI does not override the config's target language unless --target is given.
2. short_direct_translations can be written in JSON as "WORD|LANG".
3. The versioned example config is valid JSON with the documented keys.
"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from cadlingua.cli import build_parser  # noqa: E402
from cadlingua.runtime import prepare_config  # noqa: E402
from cadlingua.engines.dxf_translator import DWGDXFTranslator  # noqa: E402

EXAMPLE = ROOT / "config" / "default_config.example.json"


def test_config_target_wins_without_flag():
    args = build_parser().parse_args(["x.dxf"])
    assert args.target is None, args.target
    with tempfile.TemporaryDirectory() as tmp:
        cfg_path = Path(tmp) / "c.json"
        cfg_path.write_text(json.dumps({"target_lang": "FR", "deepl_api_key": "k",
                                        "use_glossaries": False, "clear_proxy_env": False}))
        cfg = prepare_config(config_path=cfg_path, target_lang=args.target)
        assert cfg["target_lang"] == "FR", cfg["target_lang"]
        cfg = prepare_config(config_path=cfg_path, target_lang="IT")
        assert cfg["target_lang"] == "IT", cfg["target_lang"]


def test_json_short_direct_translations():
    eng = DWGDXFTranslator.__new__(DWGDXFTranslator)
    eng.config = {"short_direct_translations": {"HOJA|DE": "BLATT"}}
    merged = eng._merged_short_direct_translations()
    assert merged == {("HOJA", "DE"): "BLATT"}, merged     # the core adds no word of its own
    eng.config["domain_pack"] = str(EXAMPLE.parents[2] / "public_corpus" / "domains" / "titleblock_es_de.json")
    eng._domain_cache = None
    merged = eng._merged_short_direct_translations()
    assert merged.get(("DE", "DE")) == "VON" and merged.get(("HOJA", "DE")) == "BLATT", merged


def test_example_config_is_valid():
    data = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    for key in ("target_lang", "glossary_ids", "domain_pack", "short_direct_translations"):
        assert key in data, key
    assert data["deepl_api_key"] == "", "the example must never carry a key"


if __name__ == "__main__":
    tests = [test_config_target_wins_without_flag, test_json_short_direct_translations,
             test_example_config_is_valid]
    for fn in tests:
        fn()
        print(f"  [PASS] {fn.__name__}")
    print(f"\nlocal-config: {len(tests)}/{len(tests)} passed.")
