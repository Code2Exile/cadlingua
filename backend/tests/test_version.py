"""One version number: the engine package owns it, the web app and the CHANGELOG agree.

Runs directly (python backend/tests/test_version.py) or via run_tests.py. Offline.
"""
from __future__ import annotations

import importlib
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPO = ROOT.parent
sys.path.insert(0, str(ROOT))


def test_one_version_everywhere():
    os.environ["ENGINE_MOCK"] = "1"
    import app.main as m
    importlib.reload(m)
    from cadlingua import __version__
    from fastapi.testclient import TestClient
    assert TestClient(m.app, base_url="http://127.0.0.1").get("/api/version").json()["version"] == __version__
    released = re.findall(r"^## \[(\d+\.\d+\.\d+)\]", (REPO / "CHANGELOG.md").read_text(encoding="utf-8"), re.M)
    assert released and released[0] == __version__, (released, __version__)
    old = "4.7" + ".5"                        # the pre-release number of the old GUI and package
    stray = [p.relative_to(REPO) for p in list(REPO.glob("backend/**/*.py")) + list(REPO.glob("engine/**/*.py"))
             if ".venv" not in p.parts and old in p.read_text(encoding="utf-8", errors="ignore")]
    assert not stray, f"old version number still in: {stray}"
    print(f"  [PASS] version {__version__} in the engine, /api/version and the CHANGELOG; no leftover old number")


if __name__ == "__main__":
    import traceback
    try:
        test_one_version_everywhere()
        print("\nversion: 1/1 passed.")
    except Exception as e:
        print(f"  [FAIL] {e}")
        traceback.print_exc(limit=3)
        sys.exit(1)
