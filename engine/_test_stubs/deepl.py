"""OFFLINE TEST STUB of the `deepl` package — NOT the real client, NOT shipped.

Why this exists: this machine's `cadlingua` conda env has ezdxf but not `deepl`,
and pip is offline here (broken TLS). The engine does `import deepl` at module load,
so the offline regression tests (smoke_offline, chaos_test) — which translate via
MockTranslator and NEVER hit the real API — can't even import the engine without it.

This stub satisfies the import + any accidental instantiation. It deliberately does
NOT implement real translation: if `translate_text` is ever called, it raises, so a
test that secretly depends on the network fails loudly instead of silently passing.

Place on PYTHONPATH for test runs only. The real `deepl>=1.20` is a prod dependency
(see engine/cadlingua/.. and backend/requirements.txt) and is NOT replaced by this.
"""
__version__ = "0.0.0-offline-stub"


class DeepLException(Exception):
    pass


class _Glossary:
    def __init__(self, name="", glossary_id="stub-id"):
        self.name = name
        self.glossary_id = glossary_id


class Translator:
    def __init__(self, auth_key=None, *args, **kwargs):
        self._auth_key = auth_key

    def translate_text(self, *args, **kwargs):
        raise DeepLException(
            "deepl OFFLINE STUB: translate_text called — a test reached the real-API "
            "path. Offline tests must use MockTranslator. Install real `deepl` to run "
            "real_deepl_smoke."
        )

    def list_glossaries(self):
        return []

    def create_glossary(self, *args, **kwargs):
        return _Glossary(kwargs.get("name", ""), "stub-id")

    def delete_glossary(self, *args, **kwargs):
        return None
