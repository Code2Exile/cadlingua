"""MTEXT inline-code tokenizer, shared by the engine, the inventory and the validator.

One tokenizer, so the three of them agree on what the visible text of an MTEXT is.
"""
from __future__ import annotations

import re

# \S<num>^<den>; , \S<num>/<den>; , \S<num>#<den>; : stacked fractions and tolerance bands.
STACK_RX = re.compile(r"\\S[^;]*[\^/#][^;]*;")


def tokenize_mtext(mtext: str) -> list[dict]:
    """Split raw MTEXT content into tokens: {"raw": <as stored>, "visible": <what is read>}."""
    tokens = []
    i = 0
    while i < len(mtext):
        char = mtext[i]

        if char == "\\" and i + 1 < len(mtext):
            code = mtext[i + 1]
            if code == "P":
                tokens.append({"raw": mtext[i:i + 2], "visible": "\n"})
                i += 2
                continue
            if code in "\\{}":
                tokens.append({"raw": mtext[i:i + 2], "visible": code})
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


def mtext_plain(mtext: str | None) -> str:
    """Visible text of raw MTEXT content, inline codes removed."""
    return "".join(token["visible"] for token in tokenize_mtext(mtext or "")).strip()


def count_stacks(mtext: str | None) -> int:
    return len(STACK_RX.findall(mtext or ""))
