"""The calls to the translator: language and glossary, fixed short answers, the number-with-unit
tokens shielded from the translator and put back afterwards, and each different text sent once,
many texts per call."""
import json
import logging
import re

import deepl

from ..deepl_client import translate_batch
from ..postconditions import UNIT_TOKEN_RX

logger = logging.getLogger(__name__)

# DeepL takes at most 50 texts and 128 KiB per request; the size leaves room for the parameters.
MAX_BATCH_TEXTS = 50
MAX_BATCH_BYTES = 100_000
# Errors that are not about a text: sending the texts of the batch one by one would only repeat them.
SERVICE_ERRORS = (deepl.AuthorizationException, deepl.QuotaExceededException,
                  deepl.TooManyRequestsException, deepl.ConnectionException)


class TranslateCallMixin:
    # Number-with-unit tokens shielded from the translator. Defined next to the validator
    # (postconditions.py) so what is protected and what is checked afterwards is one regex.
    PROTECTED_TOKEN_RX = UNIT_TOKEN_RX

    def _translation_kwargs(self, text, context=None):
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

        if context:
            kwargs["context"] = context

        return kwargs

    def _direct_answer(self, text):
        # Short-word direct override (DeepL won't translate
        # ambiguous codes like "DE" alone under source=auto).
        config = getattr(self, "config", {}) or {}
        target_prefix = str(config.get("target_lang", "EN-GB")).upper().split("-")[0]
        return self._merged_short_direct_translations().get((text.strip().upper(), target_prefix))

    def _translate_string(self, text):
        answer = self._translate_all([(text, None)])[(text, None)]
        if isinstance(answer, Exception):
            raise answer
        return answer

    def _translate_all(self, wanted):
        """{(text, context): translation, or the exception that prevented it}.

        A text that is on many labels is sent once. Texts that need the same parameters share a call.
        """
        answers, groups = {}, {}
        for key in dict.fromkeys(wanted):
            text, context = key
            direct = self._direct_answer(text)
            if direct is not None:
                answers[key] = direct
                continue
            protected_text, tokens = self._protect_translation_tokens(text)
            kwargs = self._translation_kwargs(text, context)
            if tokens:
                kwargs["tag_handling"] = "xml"
                kwargs["ignore_tags"] = ["x"]
            _, requests = groups.setdefault(json.dumps(kwargs, sort_keys=True), (kwargs, []))
            requests.append((key, protected_text, tokens))
        for kwargs, requests in groups.values():
            for batch in self._batches(requests, kwargs):
                self._translate_batch(batch, kwargs, answers)
        return answers

    @staticmethod
    def _batches(requests, kwargs):
        """Split into calls within the limits. A text over the size limit goes alone."""
        fixed = len(json.dumps(kwargs))
        batch, size = [], fixed
        for request in requests:
            length = len(json.dumps(request[1])) + 2
            if batch and (len(batch) == MAX_BATCH_TEXTS or size + length > MAX_BATCH_BYTES):
                yield batch
                batch, size = [], fixed
            batch.append(request)
            size += length
        if batch:
            yield batch

    def _translate_batch(self, batch, kwargs, answers):
        try:
            results = translate_batch(self.translator, [text for _, text, _ in batch], **kwargs)
            if len(results) != len(batch):
                raise ValueError(f"{len(results)} translations for {len(batch)} texts")
        except Exception as error:
            if len(batch) > 1 and not isinstance(error, SERVICE_ERRORS):
                # One text the service rejects must not cost the others of its call.
                logger.warning(f"A call with {len(batch)} texts failed, sending them one by one: {error}")
                for request in batch:
                    self._translate_batch([request], kwargs, answers)
            else:
                answers.update((key, error) for key, _, _ in batch)
            return
        for (key, _, tokens), result in zip(batch, results):
            answers[key] = self._restore_translation_tokens(result.text, tokens)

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
