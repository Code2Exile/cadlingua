#!/usr/bin/env python3
"""Packaging: pyproject.toml is consistent, and an installed CLI writes nothing next to itself.

  - pyproject.toml names the `cadlingua` command, takes the version from the package and lists
    the same dependencies as requirements.txt;
  - run from the repository, the CLI keeps its folders (`engine/output`, `engine/logs`,
    `engine/config`), so the README commands work as written;
  - installed with pip (the package's parent folder is then site-packages), `output/` and
    `logs/` go to the current folder, the config comes only from `--config` or CADLINGUA_CONFIG,
    and the glossary cache sits next to that config or is not written at all.

The real `pip install .` in a fresh environment is not part of the offline suite (it needs the
network); here the installed case is the same code with the package root pointed elsewhere.

Run:  python engine/tests/test_packaging.py
"""
from __future__ import annotations

import logging
import os
import sys
import tempfile
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPO = ROOT.parent
sys.path.insert(0, str(ROOT))

from cadlingua import __version__, runtime  # noqa: E402


def test_pyproject_is_consistent():
    project = tomllib.loads((REPO / "pyproject.toml").read_text(encoding="utf-8"))
    meta = project["project"]
    assert meta["name"] == "cadlingua" and meta["dynamic"] == ["version"]
    assert project["tool"]["setuptools"]["dynamic"]["version"] == {"attr": "cadlingua.__version__"}
    assert __version__ and __version__[0].isdigit()

    target = meta["scripts"]["cadlingua"]
    module, _, func = target.partition(":")
    assert callable(getattr(__import__(module, fromlist=[func]), func)), target

    required = {line.strip() for line in (REPO / "requirements.txt").read_text(encoding="utf-8").splitlines()
                if line.strip() and not line.lstrip().startswith("#")}
    declared = set(meta["dependencies"]) | set(meta["optional-dependencies"]["web"])
    assert declared == required, {"only in pyproject": declared - required,
                                  "only in requirements.txt": required - declared}
    for name in meta["license-files"]:
        assert (REPO / name).is_file(), name
    find = project["tool"]["setuptools"]["packages"]["find"]
    assert find == {"where": ["engine"], "include": ["cadlingua*"]}, find
    print(f"  [PASS] pyproject: command cadlingua -> {target}, version from the package ({__version__}), "
          f"{len(declared)} dependencies equal to requirements.txt")


def test_from_the_repository_nothing_moves():
    assert runtime.in_source_tree()
    assert runtime.app_root() == ROOT
    assert runtime.config_file() == ROOT / "config" / "default_config.json"
    assert runtime.glossary_cache_file() == ROOT / "config" / "glossary_ids.json"
    with tempfile.TemporaryDirectory() as tmp:
        assert runtime.output_path_for("plan.dxf", tmp, "de") == Path(tmp) / "plan_DE.dxf"
    print("  [PASS] from the repository: engine/ is the root, config and glossary cache in engine/config")


def test_installed_writes_in_the_current_folder_only():
    saved = (runtime.PROJECT_ROOT, Path.cwd(), os.environ.pop(runtime.CONFIG_ENV, None))
    with tempfile.TemporaryDirectory() as site, tempfile.TemporaryDirectory() as work, \
            tempfile.TemporaryDirectory() as elsewhere:
        try:
            runtime.PROJECT_ROOT = Path(site)          # as in site-packages: no engine/config beside it
            os.chdir(work)
            work_dir = Path.cwd()
            assert not runtime.in_source_tree()
            assert runtime.app_root() == work_dir

            # no default config file: built-in defaults, and no glossary cache anywhere
            assert runtime.config_file() is None and runtime.glossary_cache_file() is None
            assert runtime.load_config()["target_lang"] == "DE"

            # CADLINGUA_CONFIG, then --config, which wins; the cache goes next to the config in use
            by_env = Path(elsewhere) / "env.json"
            by_env.write_text('{"target_lang": "FR"}', encoding="utf-8")
            by_flag = Path(elsewhere) / "sub" / "flag.json"
            by_flag.parent.mkdir()
            by_flag.write_text('{"target_lang": "IT"}', encoding="utf-8")
            os.environ[runtime.CONFIG_ENV] = str(by_env)
            assert runtime.config_file() == by_env and runtime.load_config()["target_lang"] == "FR"
            assert runtime.config_file(by_flag) == by_flag and runtime.load_config(by_flag)["target_lang"] == "IT"
            assert runtime.glossary_cache_file() == Path(elsewhere) / "glossary_ids.json"
            assert runtime.glossary_cache_file(by_flag) == by_flag.parent / "glossary_ids.json"

            out = runtime.output_path_for("plan.dxf", None, "de")
            assert out == work_dir / "output" / "plan_DE.dxf" and out.parent.is_dir(), out
            log = runtime.configure_logging()
            assert log == work_dir / "logs" / "cadlingua.log" and log.is_file(), log
            assert list(Path(site).iterdir()) == [], "something was written next to the package"
        finally:
            for handler in logging.getLogger().handlers[:]:      # release logs/cadlingua.log
                handler.close()
                logging.getLogger().removeHandler(handler)
            os.chdir(saved[1])
            runtime.PROJECT_ROOT = saved[0]
            os.environ.pop(runtime.CONFIG_ENV, None)
            if saved[2] is not None:
                os.environ[runtime.CONFIG_ENV] = saved[2]
    print("  [PASS] installed: output/ and logs/ in the current folder, config only by --config or "
          "CADLINGUA_CONFIG, nothing written next to the package")


if __name__ == "__main__":
    import traceback
    tests = [test_pyproject_is_consistent, test_from_the_repository_nothing_moves,
             test_installed_writes_in_the_current_folder_only]
    failed = 0
    for fn in tests:
        try:
            fn()
        except Exception as e:
            failed += 1
            print(f"  [FAIL] {fn.__name__}: {e}")
            traceback.print_exc(limit=3)
    print(f"\npackaging: {len(tests) - failed}/{len(tests)} passed.")
    sys.exit(1 if failed else 0)
