"""Deciding whether a label is translated or kept (and why), and guessing its source language."""
import logging
import re
import unicodedata

logger = logging.getLogger(__name__)


class ClassifyMixin:
    def _should_translate_text(self, text):
        """Return False for drawing metadata, dimensions, labels, and already-English text."""
        return self._classify_text(text)[0]

    _CAD_ESCAPE_RX = re.compile(r"%%[CcDdPpUuOo]")

    # Scripts where one character is already a word.
    _ONE_CHARACTER_WORD_SCRIPTS = ("CJK", "HIRAGANA", "KATAKANA", "HANGUL")

    @classmethod
    def _has_word_in_another_script(cls, text):
        """True if `text` holds a word written in a non-Latin script: two letters in a row
        (one is enough in CJK, kana or hangul). A lone Greek letter (a symbol such as an ohm
        or a phi before a diameter) is not a word."""
        run = 0
        for char in text:
            name = unicodedata.name(char, "") if char.isalpha() else ""
            if not name or name.startswith("LATIN"):
                run = 0
                continue
            if name.startswith(cls._ONE_CHARACTER_WORD_SCRIPTS):
                return True
            run += 1
            if run >= 2:
                return True
        return False

    def _classify_text(self, text):
        """(translate?, reason). The reason is what the manifest reports for a kept label."""
        normalized = self._normalize_for_classification(text)
        if not normalized or normalized == "<>":
            return False, "empty"

        # Whitelisted short words (domain pack / config) are checked BEFORE PRESERVE_PATTERNS:
        # the two-letter code pattern would otherwise consume a word like "DE". They also bypass
        # the <=4-char uppercase guard and the alpha_count>=3 filter.
        if normalized in self._merged_short_translatable_words():
            return True, "whitelisted_short_word"

        for pattern, reason in self._merged_preserve_rules():
            if pattern.search(normalized):
                if reason == "cad_escape":
                    # The whole label is kept because of the escape. If what is left reads as
                    # translatable text (%%UTITLE), say so instead of calling it a code.
                    rest = self._CAD_ESCAPE_RX.sub(" ", normalized).strip()
                    if rest != normalized and self._classify_text(rest)[0]:
                        return False, "cad_escape_with_text"
                elif reason == "short_code" and len(normalized) == 2 and normalized.isalpha():
                    return False, "two_letter_label"
                return False, reason

        if 1 <= len(normalized) <= 4 and normalized.isupper() and normalized.isalpha():
            return False, "short_uppercase_word"

        letters = re.findall(r"[A-Za-zÁÉÍÓÚÜÑáéíóúüñ]+", normalized)
        if not letters:
            # No Latin letter. Words in another script (Cyrillic, Greek, CJK...) are text the
            # engine does not handle: say so, instead of calling the label "no letters".
            if self._has_word_in_another_script(normalized):
                return False, "unsupported_script"
            return False, "no_letters"

        en_hits = sum(1 for word in (w.lower() for w in letters) if word in self._merged_en_stopwords())
        es_hits = sum(1 for word in (w.lower() for w in letters) if word in self._merged_es_stopwords())
        if en_hits > 0 and es_hits == 0:
            if self._target_is_english():
                return False, "already_in_target_language"
            return True, "translatable"
        if es_hits > 0 and en_hits == 0 and self._target_is_spanish():
            # The same rule for the other language the classifier knows: a Spanish label is
            # not sent to be translated into Spanish.
            return False, "already_in_target_language"

        alpha_count = sum(1 for char in normalized if char.isalpha())
        digit_count = sum(1 for char in normalized if char.isdigit())
        if alpha_count >= 3 and not (digit_count > alpha_count and alpha_count < 5):
            return True, "translatable"
        if digit_count > alpha_count:
            return False, "mostly_digits"      # A-02, REF 12345: reads as a code
        return False, "short_label"            # Nº 5, S/N: one or two letters, may be a word

    def _detect_source_lang(self, text):
        config = getattr(self, "config", {}) or {}
        normalized = self._normalize_for_classification(text)
        words = [w.lower() for w in re.findall(r"[A-Za-zÁÉÍÓÚÜÑáéíóúüñ]+", normalized)]
        en_hits = sum(1 for word in words if word in self._merged_en_stopwords())
        es_hits = sum(1 for word in words if word in self._merged_es_stopwords())

        if en_hits > 0 and es_hits == 0:
            return "EN"
        if es_hits > 0 and en_hits == 0:
            return "ES"
        # H3: mixed-language ambiguity used to return None silently,
        # which short-circuits _glossary_id_for_pair and skips corpus terminology.
        # Try langdetect as tiebreaker BEFORE giving up. Same gating as the generic
        # fallback below (≥2 words AND ≥10 alpha chars).
        total_alpha = sum(len(w) for w in words)
        if (en_hits > 0 and es_hits > 0
                and not config.get("disable_langdetect")
                and len(words) >= 2
                and total_alpha >= 10):
            try:
                from langdetect import detect, DetectorFactory
                DetectorFactory.seed = 0  # determinism
                guess = detect(text)
                if guess in ("es", "ca", "gl"):
                    return "ES"
                if guess == "en":
                    return "EN"
            except Exception as e:
                logger.debug(f"langdetect tiebreaker failed for mixed-lang text: {e}")
        if en_hits > 0 and es_hits > 0:
            # H3: still ambiguous after langdetect — fall back to configured source_lang
            # so glossary still applies. Prior behavior returned None unconditionally.
            configured = config.get("source_lang")
            if configured:
                return str(configured).upper().split("-")[0]
            return None

        # Fallback: langdetect for texts with enough signal (≥2 words AND ≥10 alpha chars).
        # Short texts (1-2 words, <10 chars) are unreliable — let DeepL auto-detect instead.
        # Disable via config["disable_langdetect"] = True.
        if (not config.get("disable_langdetect")
                and len(words) >= 2
                and total_alpha >= 10):
            try:
                from langdetect import detect, DetectorFactory
                DetectorFactory.seed = 0  # determinism
                guess = detect(text)
                if guess in ("es", "ca", "gl"):
                    return "ES"
                if guess == "en":
                    return "EN"
                # Don't return "DE" — if it's already German, let DeepL pass it through
                # without forcing source=DE target=DE which DeepL may refuse to translate.
            except Exception as e:
                logger.debug(f"langdetect generic fallback failed: {e}")

        configured = config.get("source_lang")
        if configured and self._target_is_english():
            return str(configured).upper().split("-")[0]
        return None

    def _target_is_english(self):
        config = getattr(self, "config", {}) or {}
        target_lang = str(config.get("target_lang", "EN-GB")).upper()
        return target_lang.startswith("EN")

    def _target_is_spanish(self):
        config = getattr(self, "config", {}) or {}
        return str(config.get("target_lang", "EN-GB")).upper().startswith("ES")

    def _normalize_for_classification(self, text):
        normalized = text.strip()
        replacements = {
            "á": "a", "é": "e", "í": "i", "ó": "o", "ú": "u", "ü": "u", "ñ": "n",
            "Á": "A", "É": "E", "Í": "I", "Ó": "O", "Ú": "U", "Ü": "U", "Ñ": "N",
            "³": "3", "²": "2", "°": "deg",
        }
        for old, new in replacements.items():
            normalized = normalized.replace(old, new)
        return normalized
