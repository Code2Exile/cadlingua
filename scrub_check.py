#!/usr/bin/env python3
"""Secret gate.

Scans the repo for REAL secret-value shapes (not prose mentions of the
patterns — so it won't false-positive on docs that NAME the patterns). Exit 1 if any
hit → use as a CI/pre-build gate. Excludes itself + binaries.

  python scrub_check.py            # scan, print verdict, exit 0 (clean) / 1 (leak)


This one is secrets-only and meant to run fast + often.
"""
from __future__ import annotations
import re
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


def main() -> int:
    hits = []
    for p in ROOT.rglob("*"):
        if not p.is_file():
            continue
        if p.resolve() == SELF:
            continue
        if p.suffix.lower() in SKIP_SUFFIX:
            continue
        if any(part in SKIP_DIRS for part in p.parts):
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
