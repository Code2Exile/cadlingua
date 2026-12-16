"""Demo mode: run the real engine with a stand-in translator, no key and no network.

Each label is marked with the target language (``[DE] text``) instead of being translated, so you
can check the whole pipeline (read, protect, rebuild, report) before you have a DeepL key.
Shared by the CLI and the web app; switched on by ``ENGINE_DEMO=1``.
"""
from __future__ import annotations

import os

NOTE = "ENGINE_DEMO=1: demo mode. Nothing is translated; each label is only marked with the target language."


def demo_enabled() -> bool:
    return os.environ.get("ENGINE_DEMO", "0") == "1"


class DemoResult:
    def __init__(self, text: str) -> None:
        self.text = text


class DemoTranslator:
    """Stands in for the DeepL client: marks each label with the target language."""

    def translate_text(self, text, target_lang="DE", **kwargs):
        if isinstance(text, list):
            return [DemoResult(f"[{target_lang}] {t}") for t in text]
        return DemoResult(f"[{target_lang}] {text}")

    def list_glossaries(self):
        return []
