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
        """
        if not plain_text or not translated_text:
            return original

        tokens = self._tokenize_mtext(original)
        visible_positions = [i for i, token in enumerate(tokens) if token["visible"]]
        if not visible_positions:
            return original

        # H2: detect \P paragraph splits and attempt structure-preserving replacement.
        # A paragraph break, a column break and a dimension wrap all split the text into lines;
        # each is written back as the code it was, in its place.
        paragraph_split_idxs = [i for i, t in enumerate(tokens) if t["raw"] in BREAKS]
        translated_parts = translated_text.split("\n")
        if (paragraph_split_idxs
                and len(translated_parts) == len(paragraph_split_idxs) + 1):
            # Per-paragraph distribution. Compute first-visible-token index per paragraph.
            split_set = set(paragraph_split_idxs)
            para_first_visible = []
            current_first = None
            for i, t in enumerate(tokens):
                if i in split_set:
                    para_first_visible.append(current_first)
                    current_first = None
                elif t["visible"] and current_first is None:
                    current_first = i
            para_first_visible.append(current_first)

            rendered = []
            para_idx = 0
            for index, token in enumerate(tokens):
                if index in split_set:
                    rendered.append(token["raw"])
                    para_idx += 1
                    continue
                if token["visible"]:
                    if para_first_visible[para_idx] == index:
                        rendered.append(self._escape_mtext_text(translated_parts[para_idx]))
                    continue
                rendered.append(token["raw"])
            return "".join(rendered)

        # Legacy single-block path: paragraph counts mismatched or no \P at all.
        # _escape_mtext_text still converts internal \n → \P so paragraph
        # structure is partially recovered even here (format codes may stack).
        first_visible = visible_positions[0]
        last_visible = visible_positions[-1]
        rendered = []
        inserted = False

        for index, token in enumerate(tokens):
            if token["visible"]:
                if not inserted:
                    rendered.append(self._escape_mtext_text(translated_text))
                    inserted = True
                continue

            raw = token["raw"]
            if first_visible < index < last_visible and raw == r"\P":
                continue
            rendered.append(raw)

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
