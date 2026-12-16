"""The backend imports `cadlingua` as an installed package and never edits sys.path.

Before, backend/app/main.py and engine_iface.py inserted engine/ into sys.path, so the web app only
worked next to the source tree and hid a missing install. Now the README, the Dockerfile and CI run
`pip install ".[web]"` (or `pip install -r requirements-dev.txt` for development).

Runs under pytest or directly (python backend/tests/test_package_import.py). No network.
"""
from __future__ import annotations

import ast
import importlib.util
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPO = ROOT.parent
APP = ROOT / "app"


def sys_path_uses(source: str) -> list[int]:
    """Line numbers where the code reads or edits sys.path, however `sys` was imported."""
    tree = ast.parse(source)
    aliases = {"sys"}
    lines: list[int] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            aliases |= {a.asname or a.name for a in node.names if a.name == "sys"}
        elif isinstance(node, ast.ImportFrom) and node.module == "sys" and any(a.name == "path" for a in node.names):
            lines.append(node.lineno)
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and node.attr == "path" and isinstance(node.value, ast.Name) \
                and node.value.id in aliases:
            lines.append(node.lineno)
    return sorted(lines)


def test_detector_sees_every_way_of_touching_sys_path():
    """Control for the scan below: it must catch the old code, whatever the alias."""
    assert sys_path_uses("import sys\nsys.path.insert(0, 'x')\n") == [2]
    assert sys_path_uses("import sys as _sys\nif 'x' not in _sys.path:\n    _sys.path.insert(0, 'x')\n") == [2, 3]
    assert sys_path_uses("from sys import path\npath.append('x')\n") == [1]
    assert sys_path_uses("import os\nos.path.join('a', 'b')\n") == []


def test_backend_never_touches_sys_path():
    found = {p.relative_to(REPO).as_posix(): sys_path_uses(p.read_text(encoding="utf-8"))
             for p in sorted(APP.rglob("*.py"))}
    found = {name: lines for name, lines in found.items() if lines}
    assert not found, f"the backend edits or reads sys.path: {found}"
    assert any(APP.rglob("*.py")), "no backend source found: the scan proved nothing"


def test_missing_package_says_what_to_run():
    """With cadlingua not importable, importing the app stops with one instruction, not a bare ImportError."""
    env = {k: v for k, v in os.environ.items() if k not in ("DEEPL_API_KEY", "DOMAIN_PACK")}
    env.update(ENGINE_MOCK="1", PYTHONIOENCODING="utf-8")
    code = "import sys; sys.modules['cadlingua'] = None; import app.main"
    r = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
    assert r.returncode != 0
    assert "cadlingua package is not installed" in r.stderr and 'pip install ".[web]"' in r.stderr, r.stderr[-400:]


def test_the_suite_refuses_a_cadlingua_that_is_not_this_checkout():
    spec = importlib.util.spec_from_file_location("repo_conftest", REPO / "conftest.py")
    conftest = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(conftest)
    assert conftest.cadlingua_install_problem() is None, "this run imports cadlingua from the checkout"
    real = importlib.util.find_spec
    try:
        fake = importlib.util.spec_from_file_location("cadlingua", REPO.parent / "elsewhere" / "cadlingua" / "__init__.py")
        importlib.util.find_spec = lambda name, *a, **k: fake if name == "cadlingua" else real(name, *a, **k)
        problem = conftest.cadlingua_install_problem()
        assert problem and "requirements-dev.txt" in problem and "elsewhere" in problem, problem
        importlib.util.find_spec = lambda name, *a, **k: None if name == "cadlingua" else real(name, *a, **k)
        assert "not installed" in conftest.cadlingua_install_problem()
    finally:
        importlib.util.find_spec = real


if __name__ == "__main__":
    import traceback
    tests = [test_detector_sees_every_way_of_touching_sys_path, test_backend_never_touches_sys_path,
             test_missing_package_says_what_to_run, test_the_suite_refuses_a_cadlingua_that_is_not_this_checkout]
    failed = 0
    for fn in tests:
        try:
            fn()
            print(f"  [PASS] {fn.__name__}")
        except Exception as e:
            failed += 1
            print(f"  [FAIL] {fn.__name__}: {e}")
            traceback.print_exc(limit=3)
    print(f"\npackage-import: {len(tests) - failed}/{len(tests)} passed.")
    sys.exit(1 if failed else 0)
