#!/usr/bin/env python3
"""Secret gate.

Scans the repo for REAL secret-value shapes (not prose mentions of the
patterns — so it won't false-positive on docs that NAME the patterns). Exit 1 if any
hit → use as a CI/pre-build gate. Excludes itself + binaries.

Scans what git would publish (tracked + untracked, minus .gitignore), so your own
git-ignored `.env`, `engine/config/default_config.json` and runtime logs never make it
fail. Outside a git checkout (a downloaded ZIP) it walks the folder and skips what .gitignore would.

  python scrub_check.py            # scan, print verdict, exit 0 (clean) / 1 (leak)


This one is secrets-only and meant to run fast + often.
"""
from __future__ import annotations
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).parent
SELF = Path(__file__).resolve()

# Match secret VALUE shapes long enough to be real credentials.
PATTERNS = {
    "DeepL key (UUID v4 shape)": re.compile(
        r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b(:fx)?"
    ),
    "Anthropic key": re.compile(r"sk-ant-[A-Za-z0-9_\-]{20,}"),
    "hardcoded key assignment": re.compile(
        r"""(?i)(deepl_api_key|api_key|auth_key)\s*['"]?\s*[:=]\s*['"][^'"\s]{16,}['"]"""
    ),
}
SKIP_SUFFIX = {".pyc", ".pyo", ".png", ".jpg", ".jpeg", ".gif", ".webp", ".zip",
               ".exe", ".dll", ".ttf", ".woff", ".woff2", ".ico", ".dxf", ".dwg", ".pdf"}
SKIP_DIRS = {".git", "__pycache__", "node_modules", ".venv"}
# Without git (a downloaded ZIP) the folder is walked, so mirror what .gitignore keeps out:
# runtime logs and output, and the user's own .env / local config.
IGNORED_DIRS = {"logs", "output"}
IGNORED_NAMES = {".env", "default_config.json", "glossary_ids.json"}
IGNORED_SUFFIX = {".log", ".db", ".sqlite3", ".key"}


def _locally_ignored(rel: Path) -> bool:
    name = rel.name
    return (any(part in IGNORED_DIRS for part in rel.parts[:-1]) or name in IGNORED_NAMES
            or (name.startswith(".env.") and name != ".env.example")
            or rel.suffix.lower() in IGNORED_SUFFIX)


def _candidates():
    try:
        out = subprocess.run(
            ["git", "ls-files", "-co", "--exclude-standard", "-z"],
            cwd=ROOT, capture_output=True, check=True,
        ).stdout.decode("utf-8", errors="replace")
        return [ROOT / f for f in out.split("\0") if f]
    except (OSError, subprocess.CalledProcessError):
        return [p for p in ROOT.rglob("*")
                if not _locally_ignored(p.relative_to(ROOT))]


def main() -> int:
    hits = []
    for p in _candidates():
        if not p.is_file():
            continue
        if p.resolve() == SELF:
            continue
        if p.suffix.lower() in SKIP_SUFFIX:
            continue
        if any(part in SKIP_DIRS for part in p.relative_to(ROOT).parts):
            continue
        try:
            text = p.read_text(encoding="utf-8", errors="ignore")
        except Exception:
            continue
        for i, line in enumerate(text.splitlines(), 1):
            for name, rx in PATTERNS.items():
                if rx.search(line):
                    hits.append((str(p.relative_to(ROOT)), i, name))

    if hits:
        print(f"SECRET GATE FAILED — {len(hits)} hit(s):")
        for f, i, n in hits:
            print(f"  {f}:{i}  [{n}]")
        return 1
    print("SECRET GATE PASS — 0 secret-value shapes in the repo")
    return 0


if __name__ == "__main__":
    sys.exit(main())
