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


def test_config_asked_for_but_missing_stops_the_run():
    """--config and CADLINGUA_CONFIG pointing at a file that is not there used to be ignored in silence
    (built-in defaults applied). Now: ConfigError naming the path, rc 1 from the CLI, no output file."""
    import os
    import subprocess
    from cadlingua.runtime import ConfigError, load_config
    env = {k: v for k, v in os.environ.items() if k not in ("DEEPL_API_KEY", "CADLINGUA_CONFIG")}
    env.update(PYTHONIOENCODING="utf-8", ENGINE_DEMO="1")
    drawing = ROOT.parent / "public_corpus" / "demo_piece_es.dxf"
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        missing = tmp / "no_such_config.json"
        broken = tmp / "broken.json"
        broken.write_text('{"target_lang": "FR",}', encoding="utf-8")
        listed = tmp / "list.json"
        listed.write_text("[1]", encoding="utf-8")
        for path, cause in ((missing, "not found"), (broken, "not valid JSON"), (listed, "must be a JSON object")):
            try:
                load_config(path)
            except ConfigError as exc:
                assert str(path) in str(exc) and cause in str(exc), str(exc)
            else:
                raise AssertionError(f"load_config accepted {cause}")
        r = subprocess.run([sys.executable, "-m", "cadlingua.cli", str(drawing), "--config", str(missing),
                            "-o", str(tmp / "o.dxf")], cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
        errors = [l for l in r.stderr.splitlines() if l.startswith("ERROR")]
        assert r.returncode == 1 and len(errors) == 1 and str(missing) in errors[0], (r.returncode, r.stderr[-300:])
        assert not (tmp / "o.dxf").exists() and r.stdout.strip() == "", "no output and no summary"
        r = subprocess.run([sys.executable, "-m", "cadlingua.cli", str(drawing), "-o", str(tmp / "o2.dxf")],
                           cwd=ROOT, env=dict(env, CADLINGUA_CONFIG=str(missing)), capture_output=True, text=True,
                           timeout=120)
        errors = [l for l in r.stderr.splitlines() if l.startswith("ERROR")]
        assert r.returncode == 1 and len(errors) == 1 and str(missing) in errors[0] and "CADLINGUA_CONFIG" in errors[0],             (r.returncode, r.stderr[-300:])
        assert not (tmp / "o2.dxf").exists()
        # control the other way: a config that exists still applies
        good = tmp / "good.json"
        good.write_text(json.dumps({"target_lang": "FR"}), encoding="utf-8")
        assert load_config(good)["target_lang"] == "FR"
    # the optional default file of the repository stays optional
    assert load_config()["target_lang"]


def test_example_config_is_valid():
    data = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    for key in ("target_lang", "glossary_ids", "domain_pack", "short_direct_translations"):
        assert key in data, key
    assert data["deepl_api_key"] == "", "the example must never carry a key"


if __name__ == "__main__":
    tests = [test_config_target_wins_without_flag, test_json_short_direct_translations,
             test_config_asked_for_but_missing_stops_the_run, test_example_config_is_valid]
    for fn in tests:
        fn()
        print(f"  [PASS] {fn.__name__}")
    print(f"\nlocal-config: {len(tests)}/{len(tests)} passed.")
