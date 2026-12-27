#!/usr/bin/env python3
"""Run the whole offline test suite (no DeepL key, no network).

    pip install -r requirements-dev.txt     # the package from this checkout (editable, with the web extra), pytest and pytest-cov
    python run_tests.py

It runs pytest over backend/tests and engine/tests (configured in pyproject.toml) and
then the checks that are whole-run scripts rather than test functions, and reports PASS/FAIL per
file. It also measures the coverage of the pytest run and fails under the minimum in pyproject.toml
([tool.coverage.report] fail_under). Every test file also runs on its own: `python engine/tests/test_inventory.py`, or
`python -m pytest engine/tests/test_inventory.py`.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent

# Whole-run checks: each is one script with its own exit code.
SCRIPTS = [
    ROOT / "engine" / "tests" / "chaos_test.py",
    ROOT / "engine" / "tests" / "headless_dryrun.py",
    ROOT / "engine" / "validate_demo_corpus.py",
    ROOT / "scrub_check.py",
]

_RESULT = re.compile(r"^(PASSED|FAILED|ERROR) ([^\s:]+\.py)(?:::(\S+))?")


def _env() -> dict[str, str]:
    env = dict(os.environ, ENGINE_MOCK="1", PYTHONIOENCODING="utf-8")
    env.pop("DEEPL_API_KEY", None)
    return env


def _run_pytest() -> tuple[dict[str, list[int]], str, int]:
    """Per test file: [passed, not passed]. Also pytest's output and exit code."""
    proc = subprocess.run([sys.executable, "-m", "pytest", "-rA", "-q", "--no-header", "-p", "no:cacheprovider",
                           "--cov", "--cov-report=term:skip-covered"],
                          cwd=ROOT, env=_env(), capture_output=True, text=True,
                          encoding="utf-8", errors="replace")
    files: dict[str, list[int]] = {}
    for line in proc.stdout.splitlines():
        match = _RESULT.match(line)
        if match:
            counts = files.setdefault(match.group(2).replace("\\", "/"), [0, 0])
            counts[0 if match.group(1) == "PASSED" else 1] += 1
    return files, proc.stdout + proc.stderr, proc.returncode


def main() -> int:
    try:
        import pytest  # noqa: F401
        import pytest_cov  # noqa: F401
    except ImportError:
        print("pytest or pytest-cov is not installed. Install the test tools first:\n"
              "    pip install -r requirements-dev.txt")
        return 2

    total = 0
    failed: list[str] = []

    files, output, code = _run_pytest()
    for name in sorted(files):
        passed, bad = files[name]
        ok = bad == 0
        total += 1
        print(f"{'PASS' if ok else 'FAIL'}  {name:45s} {passed}/{passed + bad} tests passed")
        if not ok:
            failed.append(name)
    coverage = re.search(r"^TOTAL\s.*?([\d.]+)%", output, re.M)
    if coverage:
        print(f"      coverage of the pytest run: {coverage.group(1)} %")
    if "Coverage failure" in output:
        total += 1
        failed.append("coverage")
        print("FAIL  coverage is under the minimum (fail_under in pyproject.toml)")
    if code != 0 and not failed:
        # pytest itself failed (collection error, bad option): never report that as green.
        total += 1
        failed.append("pytest")
        print(f"FAIL  {'pytest':45s} exit code {code} without a failed test")
    if code != 0:
        print(output[-4000:])

    for path in SCRIPTS:
        proc = subprocess.run([sys.executable, str(path)], cwd=ROOT, env=_env(),
                              capture_output=True, text=True, encoding="utf-8", errors="replace")
        ok = proc.returncode == 0
        total += 1
        last = (proc.stdout.strip().splitlines() or [""])[-1][:90]
        print(f"{'PASS' if ok else 'FAIL'}  {path.relative_to(ROOT).as_posix():45s} {last}")
        if not ok:
            failed.append(path.relative_to(ROOT).as_posix())
            print(proc.stdout[-2000:], proc.stderr[-2000:], sep="\n")

    tests = sum(passed + bad for passed, bad in files.values())
    print(f"\n{total - len(failed)}/{total} test files passed ({tests} tests with pytest, "
          f"{len(SCRIPTS)} whole-run checks)")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
