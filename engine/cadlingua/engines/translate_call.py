"""The call to the translator for one string: language and glossary, fixed short answers, and
the number-with-unit tokens shielded from the translator and put back afterwards."""
import re

from ..postconditions import UNIT_TOKEN_RX


class TranslateCallMixin:
    # Number-with-unit tokens shielded from the translator. Defined next to the validator
    # (postconditions.py) so what is protected and what is checked afterwards is one regex.
    PROTECTED_TOKEN_RX = UNIT_TOKEN_RX

    def _translation_kwargs(self, text):
        config = getattr(self, "config", {}) or {}
        target_lang = str(config.get("target_lang", "EN-GB")).upper()
        source_lang = self._detect_source_lang(text)

        kwargs = {
            "target_lang": target_lang,
            "preserve_formatting": True,
            "model_type": "prefer_quality_optimized",
        }
        if source_lang:
            kwargs["source_lang"] = source_lang

        glossary_id = self._glossary_id_for_pair(source_lang, target_lang)
        if glossary_id:
            kwargs["glossary"] = glossary_id

        context = getattr(self, "_context", None)
        if context:
            kwargs["context"] = context

        return kwargs

    def _translate_string(self, text):
        # Short-word direct override (DeepL won't translate
        # ambiguous codes like "DE" alone under source=auto).
        config = getattr(self, "config", {}) or {}
        target_prefix = str(config.get("target_lang", "EN-GB")).upper().split("-")[0]
        direct_table = self._merged_short_direct_translations()
        direct = direct_table.get((text.strip().upper(), target_prefix))
        if direct is not None:
            return direct

        protected_text, protected_tokens = self._protect_translation_tokens(text)
        kwargs = self._translation_kwargs(text)
        if protected_tokens:
            kwargs["tag_handling"] = "xml"
            kwargs["ignore_tags"] = ["x"]
        result = self.translator.translate_text(protected_text, **kwargs)
        return self._restore_translation_tokens(result.text, protected_tokens)

    def _protect_translation_tokens(self, text):
        # When tag_handling='xml' is enabled in
        # DeepL kwargs, literal '&', '<', '>' in CAD text corrupt the XML parser.
        # Escape the non-token segments and emit placeholders verbatim.
        protected_tokens = []
        parts = []
        last_end = 0
        for m in self.PROTECTED_TOKEN_RX.finditer(text):
            segment = text[last_end:m.start()]
            if segment:
                parts.append(
                    segment.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
                )
            protected_tokens.append(m.group(0))
            parts.append(f'<x id="{len(protected_tokens) - 1}"/>')
            last_end = m.end()
        if not protected_tokens:
            return text, []
        tail = text[last_end:]
        if tail:
            parts.append(
                tail.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            )
        return "".join(parts), protected_tokens

    def _restore_translation_tokens(self, text, protected_tokens):
        restored = text
        for index, token in enumerate(protected_tokens):
            # lambda guards against backreference chars (\1, \\, etc.) in token.
            restored = re.sub(
                rf"<x\s+id=[\"']{index}[\"']\s*/>",
                lambda m, t=token: t,
                restored,
            )
            restored = re.sub(
                rf"<x\s+id=[\"']{index}[\"']\s*>\s*</x>",
                lambda m, t=token: t,
                restored,
            )
        if protected_tokens:
            restored = (
                restored.replace("&lt;", "<")
                .replace("&gt;", ">")
                .replace("&amp;", "&")
            )
        return restored

    def _glossary_id_for_pair(self, source_lang, target_lang):
        if not source_lang:
            return None

        config = getattr(self, "config", {}) or {}
        source = str(source_lang).upper().split("-")[0]
        target = str(target_lang).upper().split("-")[0]
        pair = f"{source}-{target}"

        glossary_ids = config.get("glossary_ids") or {}
        if pair in glossary_ids:
            return glossary_ids[pair]

        legacy_glossary = config.get("glossary_id")
        legacy_source = str(config.get("source_lang", "ES")).upper().split("-")[0]
        legacy_target = str(config.get("target_lang", "EN-GB")).upper().split("-")[0]
        if legacy_glossary and pair == f"{legacy_source}-{legacy_target}":
            return legacy_glossary
        return None
