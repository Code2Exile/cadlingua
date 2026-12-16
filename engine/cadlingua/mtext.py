"""MTEXT inline-code tokenizer, shared by the engine, the inventory and the validator.

One tokenizer, so the three of them agree on what the visible text of an MTEXT is.
"""
from __future__ import annotations

import re

# \S<num>^<den>; , \S<num>/<den>; , \S<num>#<den>; : stacked fractions and tolerance bands.
STACK_RX = re.compile(r"\\S[^;]*[\^/#][^;]*;")


NBSP = "\u00a0"
_NBSP_CODE = "\\~"

# Codes that break the line: paragraph, column, dimension wrap. Each is written back in its place.
_BREAK_CODES = frozenset("PNX")
BREAKS = frozenset("\\" + code for code in _BREAK_CODES)

# Inline codes that are complete in two characters (every other alphabetic code ends at a ";").
_TWO_CHARACTER_CODES = frozenset("LlOoKk")


def tokenize_mtext(mtext: str) -> list[dict]:
    """Split raw MTEXT content into tokens: {"raw": <as stored>, "visible": <what is read>}."""
    tokens = []
    i = 0
    while i < len(mtext):
        char = mtext[i]

        if char == "\\" and i + 1 < len(mtext):
            code = mtext[i + 1]
            if code in _BREAK_CODES:
                # A new paragraph (P), a new column (N) or the wrap of a dimension text (X): a
                # line break for whoever reads the text. Read as nothing, a column break glued
                # the last word of one column to the first of the next ("Line 1Line 2").
                tokens.append({"raw": mtext[i:i + 2], "visible": "\n"})
                i += 2
                continue
            if code in "\\{}":
                tokens.append({"raw": mtext[i:i + 2], "visible": code})
                i += 2
                continue
            if code == "~":
                # Non-breaking space. It is read as one (U+00A0) and written back as this code.
                tokens.append({"raw": mtext[i:i + 2], "visible": NBSP})
                i += 2
                continue
            if code == "S":
                end = mtext.find(";", i + 2)
                if end != -1:
                    raw = mtext[i:end + 1]
                    # Lossy by design: stack fractions/tolerance bands such as
                    # \SH7^h6; are rendered as readable text for extraction.
                    visible = raw[2:-1].replace("#", "/").replace("^", "/")
                    tokens.append({"raw": raw, "visible": visible})
                    i = end + 1
                    continue
            if code == "U" and mtext[i + 2:i + 3] == "+" and _is_hex4(mtext[i + 3:i + 7]):
                # A character written as its code point, backslash U+00B0 (AutoCAD does this
                # for the degree sign). It is text, not a format code.
                tokens.append({"raw": mtext[i:i + 7], "visible": chr(int(mtext[i + 3:i + 7], 16))})
                i += 7
                continue
            if code in _TWO_CHARACTER_CODES:
                # Underline (L l), overline (O o) and strike-through (K k) are two characters
                # with no ";" after them. Looking for a ";" swallowed the text that follows, a
                # whole underlined heading, as if it were part of the code: it was never sent
                # to the translator.
                tokens.append({"raw": mtext[i:i + 2], "visible": ""})
                i += 2
                continue
            if code.isalpha():
                end = mtext.find(";", i + 2)
                if end != -1:
                    tokens.append({"raw": mtext[i:end + 1], "visible": ""})
                    i = end + 1
                    continue
                tokens.append({"raw": mtext[i:i + 2], "visible": ""})
                i += 2
                continue

        if char in "{}":
            tokens.append({"raw": char, "visible": ""})
        else:
            tokens.append({"raw": char, "visible": char})
        i += 1
    return tokens


def _is_hex4(chunk: str) -> bool:
    return len(chunk) == 4 and all(ch in "0123456789abcdefABCDEF" for ch in chunk)


def format_displaced(original: str | None, final: str | None) -> bool:
    """True when writing `final` moved or dropped inline format that `original` had.

    A translation is written as one piece per line (paragraph, column or dimension line), at
    the first text of that line. A code that sat between two pieces of text of the same line
    (a colour or a height around one word) therefore no longer wraps what it wrapped. Also true
    when a paragraph break, a column break or a non-breaking space was lost on the way.
    """
    tokens = tokenize_mtext(original or "")
    text_seen = code_after_text = False
    for token in tokens:
        if token["raw"] in BREAKS:
            text_seen = code_after_text = False
        elif token["visible"]:
            if code_after_text:
                return True
            text_seen = True
        elif text_seen:
            code_after_text = True
    written = tokenize_mtext(final or "")

    def count(sequence, raw):
        return sum(1 for token in sequence if token["raw"] == raw)

    return (any(count(tokens, code) != count(written, code) for code in BREAKS)
            or count(tokens, _NBSP_CODE) > count(written, _NBSP_CODE))


def mtext_plain(mtext: str | None) -> str:
    """Visible text of raw MTEXT content, inline codes removed."""
    return "".join(token["visible"] for token in tokenize_mtext(mtext or "")).strip()


def count_stacks(mtext: str | None) -> int:
    return len(STACK_RX.findall(mtext or ""))
