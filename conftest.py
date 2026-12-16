"""pytest setup shared by backend/tests, trust/tests and engine/tests.

Every test starts from the same offline environment (mock engine, no DeepL key) and gets back the
environment variables, the working folder and the log handlers it found, so a test that switches
the engine mode or the folder cannot change the result of the next one. Each test file also runs
on its own as a script (`python engine/tests/test_inventory.py`) without any of this.
"""
from __future__ import annotations

import importlib.util
import logging
import os
from pathlib import Path

import pytest

_ENGINE = Path(__file__).resolve().parent / "engine"

_OFFLINE = {"ENGINE_MOCK": "1", "PYTHONIOENCODING": "utf-8"}
_CLEARED = ("DEEPL_API_KEY", "ENGINE_DEMO", "DOMAIN_PACK", "CADLINGUA_CONFIG")

# Also while the test files are imported: some of them import the web app at module level, and
# the app refuses to start without a key unless it is told to use the mock engine.
os.environ.update(_OFFLINE)
for _name in _CLEARED:
    os.environ.pop(_name, None)


def cadlingua_install_problem() -> str | None:
    """None when `cadlingua` resolves to this checkout's engine/ folder; else what to run.

    The backend imports the package like any other (it no longer edits sys.path), so the suite needs it
    installed from this checkout in editable mode. A copy installed from somewhere else, or an old
    non-editable one, would test different code from the one in the working tree."""
    try:
        spec = importlib.util.find_spec("cadlingua")
    except (ImportError, ValueError):
        spec = None
    origin = Path(spec.origin).resolve() if spec and spec.origin else None
    if origin is not None and _ENGINE.resolve() in origin.parents:
        return None
    where = f"found at {origin}" if origin else "not installed"
    return (f"The cadlingua package is {where}, not from this checkout ({_ENGINE}). "
            "Install it in editable mode first:  pip install -r requirements-dev.txt")


def pytest_configure(config):
    problem = cadlingua_install_problem()
    if problem:
        pytest.exit(problem, returncode=2)


@pytest.fixture(autouse=True)
def offline_environment():
    saved_env = dict(os.environ)
    saved_cwd = os.getcwd()
    root = logging.getLogger()
    saved_handlers, saved_level = root.handlers[:], root.level
    os.environ.update(_OFFLINE)
    for name in _CLEARED:
        os.environ.pop(name, None)
    try:
        yield
    finally:
        os.chdir(saved_cwd)
        os.environ.clear()
        os.environ.update(saved_env)
        for handler in root.handlers[:]:
            if handler not in saved_handlers:
                root.removeHandler(handler)
                handler.close()
        for handler in saved_handlers:
            if handler not in root.handlers:
                root.addHandler(handler)
        root.setLevel(saved_level)


@pytest.hookimpl(wrapper=True)
def pytest_runtest_call(item):
    """Two older test files (engine/tests/test_telemetry_t4.py, trust/tests/test_adjudicator.py)
    do not assert: their `check()` records a failed check in a module list that only their own
    `main()` reads. Without this, those tests would pass under pytest whatever they found."""
    module = getattr(item, "module", None)
    lists = [value for name in ("_fail", "_failures")
             if isinstance(value := getattr(module, name, None), list)]
    before = [len(recorded) for recorded in lists]
    result = yield
    new = [entry for recorded, count in zip(lists, before) for entry in recorded[count:]]
    if new:
        pytest.fail(f"failed checks: {new}", pytrace=False)
    return result
