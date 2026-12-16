#!/usr/bin/env python3
"""Run the whole offline test suite (no DeepL key, no network).

Each test file is a standalone script; this runner executes them one by one with
ENGINE_MOCK=1 and AUTH_DEV=1 and reports PASS/FAIL per file.

    python run_tests.py
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent

TESTS = [
    *sorted((ROOT / "backend" / "tests").glob("test_*.py")),
    *sorted((ROOT / "trust" / "tests").glob("test_*.py")),
    *sorted((ROOT / "engine" / "tests").glob("test_*.py")),
    ROOT / "engine" / "tests" / "smoke_offline.py",
    ROOT / "engine" / "tests" / "h_fixes_regression.py",
    ROOT / "engine" / "tests" / "chaos_test.py",
    ROOT / "engine" / "tests" / "headless_dryrun.py",
    ROOT / "engine" / "validate_demo_corpus.py",
    ROOT / "scrub_check.py",
]


def main() -> int:
    env = dict(os.environ, ENGINE_MOCK="1", AUTH_DEV="1", PYTHONIOENCODING="utf-8")
    env.pop("DEEPL_API_KEY", None)
    failed = []
    for path in TESTS:
        proc = subprocess.run([sys.executable, str(path)], cwd=ROOT, env=env,
                              capture_output=True, text=True, encoding="utf-8", errors="replace")
        ok = proc.returncode == 0
        last = (proc.stdout.strip().splitlines() or [""])[-1][:90]
        print(f"{'PASS' if ok else 'FAIL'}  {path.relative_to(ROOT).as_posix():45s} {last}")
        if not ok:
            failed.append(path)
            print(proc.stdout[-2000:], proc.stderr[-2000:], sep="\n")
    print(f"\n{len(TESTS) - len(failed)}/{len(TESTS)} test files passed")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
