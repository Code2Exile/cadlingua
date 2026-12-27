# ====================================================================
# DEEPL NATIVE GLOSSARY MANAGER (open-source · per company)
# ====================================================================
#
# Manages DeepL-side native glossaries for maximum precision on technical
# terminology. The MACHINE (this manager) ships; the CONTENT (the term mappings)
# does not: it belongs to each company's drawings, so this starts EMPTY and you
# supply your own.
#
# FEATURES:
# - Creates/manages glossaries directly in the DeepL API
# - Uses glossary_id in translate_text for maximum precision
# - DeepL adapts terms grammatically (not simple search/replace)
# - Per-language-pair glossaries + glossary_id cache
#
# CONFIG:
# - api_key       : DeepL key (env DEEPL_API_KEY only — never hardcoded)
# - name_prefix   : glossary name prefix (default "Glossary_"); set per brand or company
# - technical_glossaries : injected per company; EMPTY by default (no client IP)
#
# BASED ON: DeepL API v3 Glossaries
# ====================================================================

import deepl

from ..deepl_client import make_client  # honours REQUESTS_CA_BUNDLE / SSL_CERT_FILE
import logging
import os
from typing import Dict, Optional

logger = logging.getLogger(__name__)

DEFAULT_NAME_PREFIX = "Glossary_"


class DeepLGlossaryManager:
    """Per-company DeepL glossary manager. Ships empty: the terminology is yours to
    supply, it is not bundled."""

    def __init__(self, api_key: str, name_prefix: str = DEFAULT_NAME_PREFIX,
                 technical_glossaries: Optional[Dict[str, Dict[str, str]]] = None):
        self.translator = make_client(api_key)
        self.name_prefix = name_prefix or DEFAULT_NAME_PREFIX
        self.glossary_cache: Dict[str, str] = {}  # {lang_pair: glossary_id}

        # Per-company term mappings, e.g. {"ES-DE": {"term": "Übersetzung", ...}}.
        # EMPTY by default in the open-source — NO bundled client/vendor content.
        # The user supplies these at runtime (the curation = the service).
        self.technical_glossaries: Dict[str, Dict[str, str]] = dict(technical_glossaries or {})

        logger.info("DeepLGlossaryManager initialised (prefix=%s, pairs=%d)",
                    self.name_prefix, len(self.technical_glossaries))

    def get_or_create_glossary(self, source_lang: str, target_lang: str) -> Optional[str]:
        """Get or create a native DeepL glossary for the language pair.

        Returns glossary_id if it exists/was created, else None.
        """
        try:
            source_lang = source_lang.upper().split('-')[0]
            target_lang = target_lang.upper().split('-')[0]
            lang_pair = f"{source_lang}-{target_lang}"

            if lang_pair in self.glossary_cache:
                logger.debug(f"Using cached glossary_id for {lang_pair}")
                return self.glossary_cache[lang_pair]

            if lang_pair not in self.technical_glossaries:
                logger.debug(f"No glossary defined for {lang_pair}")
                return None

            glossary_name = f"{self.name_prefix}{lang_pair}_Technical"

            existing_glossaries = self.translator.list_glossaries()
            for glossary in existing_glossaries:
                if glossary.name == glossary_name:
                    logger.info(f"Found existing DeepL glossary: {glossary_name} (ID: {glossary.glossary_id})")
                    self.glossary_cache[lang_pair] = glossary.glossary_id
                    return glossary.glossary_id

            entries = self.technical_glossaries[lang_pair]
            if not entries:
                logger.debug(f"Glossary for {lang_pair} is empty — skipping creation")
                return None
            logger.info(f"Creating new DeepL glossary: {glossary_name} with {len(entries)} entries")

            glossary = self.translator.create_glossary(
                name=glossary_name,
                source_lang=source_lang,
                target_lang=target_lang,
                entries=entries
            )

            self.glossary_cache[lang_pair] = glossary.glossary_id
            logger.info(f"Created DeepL glossary: {glossary_name} (ID: {glossary.glossary_id})")

            return glossary.glossary_id

        except Exception as e:
            logger.error(f"Error managing DeepL glossary for {source_lang}-{target_lang}: {e}")
            return None

    def delete_all_glossaries(self):
        """Delete all glossaries created by this manager (matched by name prefix). Reset/testing."""
        try:
            glossaries = self.translator.list_glossaries()
            for glossary in glossaries:
                if glossary.name.startswith(self.name_prefix):
                    self.translator.delete_glossary(glossary.glossary_id)
                    logger.info(f"Deleted glossary: {glossary.name}")
            self.glossary_cache.clear()
        except Exception as e:
            logger.error(f"Error deleting glossaries: {e}")

    def update_glossary_terms(self, lang_pair: str, new_terms: Dict[str, str]):
        """Update a glossary's terms (delete + recreate).

        Args:
            lang_pair: e.g. 'ES-DE'
            new_terms: {source_term: target_term}
        """
        try:
            if lang_pair in self.technical_glossaries:
                self.technical_glossaries[lang_pair].update(new_terms)
            else:
                self.technical_glossaries[lang_pair] = dict(new_terms)

            # By name, not from the cache: the cache is empty in a new process, and the glossary an
            # earlier one created would be found again and kept with its old terms.
            glossary_name = f"{self.name_prefix}{lang_pair}_Technical"
            for glossary in self.translator.list_glossaries():
                if glossary.name == glossary_name:
                    self.translator.delete_glossary(glossary.glossary_id)
                    logger.info(f"Deleted old glossary for {lang_pair}")
            self.glossary_cache.pop(lang_pair, None)

            source, target = lang_pair.split('-')
            glossary_id = self.get_or_create_glossary(source, target)

            if glossary_id:
                logger.info(f"Updated glossary for {lang_pair} with "
                            f"{len(self.technical_glossaries[lang_pair])} terms")
                return True
            return False

        except Exception as e:
            logger.error(f"Error updating glossary for {lang_pair}: {e}")
            return False


# Example usage (open-source: key from env, glossaries empty by default)
if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)

    api_key = os.environ.get("DEEPL_API_KEY", "")  # open-source: env-only, never hardcoded
    # Per-company terms would be injected here; empty by default (no bundled content).
    manager = DeepLGlossaryManager(api_key, name_prefix=DEFAULT_NAME_PREFIX,
                                   technical_glossaries={})

    for source, target in [('ES', 'DE'), ('EN', 'DE')]:
        glossary_id = manager.get_or_create_glossary(source, target)
        print(f"{source}-{target}: {glossary_id}")
