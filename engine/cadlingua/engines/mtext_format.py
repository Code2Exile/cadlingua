"""Writing a translation back into MTEXT content without losing its inline format codes."""
import re

from ..mtext import BREAKS, NBSP, tokenize_mtext


class MTextFormatMixin:
    def _extract_plain_text(self, mtext):
        """Extract plain text from MTEXT removing formatting codes"""
        return "".join(token["visible"] for token in self._tokenize_mtext(mtext)).strip()

    def _preserve_mtext_format(self, original, plain_text, translated_text):
        """Preserve MTEXT formatting when replacing text.

        H2: when the original has \\P paragraph breaks AND the
        translated text has the same number of \\n separators, distribute
        translated paragraphs across the visible-token buckets so that
        per-paragraph format codes (e.g. `\\F<font>;X\\P\\F<font2>;Y`) stay
        attached to their content. Falls back to legacy single-block insertion
        when paragraph counts don't match (DeepL collapsed/expanded paragraphs).
        Column breaks and dimension wraps split lines the same way. A break that
        comes before the first text or after the last one is not part of the
        translation and stays where it was.
        """
        if not plain_text or not translated_text:
            return original

        tokens = self._tokenize_mtext(original)
        # The text runs from the first token a person reads to the last one. The translator was
        # given that text with nothing around it (`plain_text` is stripped), so a break or a blank
        # before or after it is not a line of the translation: it is written back as it was. Counted
        # as a line, a column break that opened or closed the label had no translated line to go
        # with it and was dropped.
        text_positions = [i for i, token in enumerate(tokens) if token["visible"].strip()]
        if not text_positions:
            return original
        first_text, last_text = text_positions[0], text_positions[-1]

        # H2: detect \P paragraph splits and attempt structure-preserving replacement.
        # A paragraph break, a column break and a dimension wrap all split the text into lines;
        # each is written back as the code it was, in its place.
        split_set = {i for i in range(first_text, last_text) if tokens[i]["raw"] in BREAKS}
        translated_parts = translated_text.split("\n")
        if split_set and len(translated_parts) == len(split_set) + 1:
            # Per-line distribution: the translation of a line goes where its first text was.
            line_slots = []
            current_first = None
            for i in range(first_text, last_text + 1):
                if i in split_set:
                    line_slots.append(current_first)
                    current_first = None
                elif tokens[i]["visible"] and current_first is None:
                    current_first = i
            line_slots.append(current_first)

            rendered = []
            line = 0
            for index, token in enumerate(tokens):
                if not first_text <= index <= last_text:
                    rendered.append(token["raw"])
                elif index in split_set:
                    rendered.append(token["raw"])
                    line += 1
                elif token["visible"]:
                    if line_slots[line] == index:
                        rendered.append(self._escape_mtext_text(translated_parts[line]))
                else:
                    rendered.append(token["raw"])
            return "".join(rendered)

        # Single-block path: the translator returned another number of lines, or there is one line.
        # The translation replaces the whole text at its first token, and _escape_mtext_text writes
        # its line breaks as \P; the breaks the text had inside are gone (the label is then reported
        # as `inline_format_moved`). What stood before and after the text stays.
        rendered = []
        for index, token in enumerate(tokens):
            if not first_text <= index <= last_text:
                rendered.append(token["raw"])
            elif token["visible"]:
                if index == first_text:
                    rendered.append(self._escape_mtext_text(translated_text))
            else:
                rendered.append(token["raw"])
        return "".join(rendered)

    # generalization: AMGDT-class symbol fonts.
    # In AutoCAD's AMGDT.SHX (and similar GD&T fonts) some lowercase ASCII
    # chars render as engineering symbols — most notably `q` → ℄ (centerline).
    # When such a glyph prefixes a translatable word (e.g. `qCONVEYOR`), DeepL
    # treats the whole thing as one technical token. We detect AMGDT-class
    # context via the MTEXT format code `\F<font>|...;` and strip the prefix
    # glyph before translation, re-prepending after.
    SYMBOL_FONTS = frozenset({"amgdt", "amgdtsym", "gdt"})

    _SYMBOL_FONT_RX = re.compile(r"\\F([A-Za-z]+)\|", re.IGNORECASE)

    _SYMBOL_PREFIX_RX = re.compile(r"^([a-z])([A-Z]{2,})")

    def _has_symbol_font(self, mtext):
        """True iff `mtext` contains an `\\F<font>|...;` directive whose
        font is in SYMBOL_FONTS (lowercase compared)."""
        for m in self._SYMBOL_FONT_RX.finditer(mtext or ""):
            if m.group(1).lower() in self.SYMBOL_FONTS:
                return True
        return False

    def _tokenize_mtext(self, mtext):
        return tokenize_mtext(mtext)

    def _escape_mtext_text(self, text):
        return (
            text.replace("\\", r"\\")
            .replace("{", r"\{")
            .replace("}", r"\}")
            .replace("\r\n", "\n")
            .replace("\r", "\n")
            .replace("\n", r"\P")
            .replace(NBSP, r"\~")      # a non-breaking space goes back as its MTEXT code
        )
