"""The labels around a label, as DeepL `context` (option `deepl_context`, off by default).

A label is short and is sent on its own, so an ambiguous word (PLANTA: a storey, a factory or a plant)
gives DeepL nothing to choose by. The context influences the translation, is not translated and, as DeepL
documents it, is not billed. Only labels that are sent to be translated anyway are used, so no other text
of the drawing leaves the machine.
"""
from collections import defaultdict
from heapq import nsmallest
from math import dist

from ..inventory import text_position

MAX_LABELS = 8
MAX_CHARACTERS = 500


class ContextMixin:
    def _labels_by_container(self, inventory):
        """{container: [(position, text)]} of the labels that will be translated, read before any is."""
        found = defaultdict(list)
        if not (getattr(self, "config", {}) or {}).get("deepl_context"):
            return found
        for slot in inventory:
            if slot.kind == "opaque" or not slot.writable:
                continue
            text = slot.visible(slot.read())
            position = text_position(slot.entity)
            if position and self._should_translate_text(text):
                found[slot.container].append((position, text))
        return found

    def _context_for(self, slot, text):
        """The nearest labels in the same container and language, nearest first; None without any."""
        labels = getattr(self, "_neighbours", {}).get(slot.container)
        here = text_position(slot.entity) if labels else None
        if not here:
            return None
        language, chosen, length = self._detect_source_lang(text), [], 0
        # A few more than needed: some are dropped below.
        for _, other in nsmallest(4 * MAX_LABELS, labels, key=lambda label: dist(here, label[0])):
            if other == text or other in chosen or len(chosen) == MAX_LABELS:
                continue
            other_language = self._detect_source_lang(other)
            if language and other_language and language != other_language:
                continue                        # the context has to be in the language of the text
            if length + len(other) > MAX_CHARACTERS:
                continue
            chosen.append(other)
            length += len(other)
        return "\n".join(chosen) or None
