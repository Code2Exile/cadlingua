"""Check a domain pack before anything runs.

A domain pack is the per-company tuning JSON (``domain_pack`` in the config, ``DOMAIN_PACK`` for the
web app). A pack that cannot be read used to turn into an empty one without a word, so a typo in the
path or a stray comma silently switched the company vocabulary off. ``check_domain_pack`` fails with the
file path and the cause instead, at startup.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

_LIST_KEYS = ("preserve_patterns", "preserve_proper_nouns", "en_stopwords", "es_stopwords",
              "short_translatable_words")


class DomainPackError(RuntimeError):
    """A domain pack that is missing, not valid JSON or not shaped as expected."""


def check_domain_pack(path: str | Path | None) -> dict[str, Any]:
    """Return the parsed pack, or raise DomainPackError naming the path and the cause.

    ``None`` or an empty path means no pack was asked for and returns an empty dict.
    """
    if path is None or not str(path).strip():
        return {}
    pack_path = Path(str(path).strip())
    try:
        text = pack_path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise DomainPackError(f"Domain pack not found: {pack_path}") from None
    except OSError as exc:
        raise DomainPackError(f"Domain pack {pack_path} cannot be read: {exc.strerror or exc}") from None
    try:
        pack = json.loads(text)
    except json.JSONDecodeError as exc:
        raise DomainPackError(
            f"Domain pack {pack_path} is not valid JSON: {exc.msg} (line {exc.lineno}, column {exc.colno})"
        ) from None
    if not isinstance(pack, dict):
        raise DomainPackError(f"Domain pack {pack_path} must be a JSON object, not {type(pack).__name__}")
    for key in _LIST_KEYS:
        if key in pack and not isinstance(pack[key], list):
            raise DomainPackError(f"Domain pack {pack_path}: \"{key}\" must be a list")
    for pattern in pack.get("preserve_patterns", []):
        try:
            re.compile(str(pattern))
        except re.error as exc:
            raise DomainPackError(
                f"Domain pack {pack_path}: invalid regular expression in \"preserve_patterns\" "
                f"({pattern!r}): {exc}") from None
    abbreviations = pack.get("overflow_abbreviations", [])
    if not isinstance(abbreviations, list) or any(
            not isinstance(pair, (list, tuple)) or len(pair) != 2 for pair in abbreviations):
        raise DomainPackError(f"Domain pack {pack_path}: \"overflow_abbreviations\" must be a list of [from, to] pairs")
    if any(not isinstance(w, str) or not w.strip() for w in pack.get("short_translatable_words", [])):
        raise DomainPackError(f"Domain pack {pack_path}: \"short_translatable_words\" must hold non-empty strings")
    direct = pack.get("short_direct_translations", {})
    if not isinstance(direct, dict) or any(
            not isinstance(k, str) or k.count("|") != 1 or not all(k.split("|")) or not isinstance(v, str)
            for k, v in direct.items()):
        raise DomainPackError(
            f"Domain pack {pack_path}: \"short_direct_translations\" must map \"WORD|LANG\" to a string")
    return pack
