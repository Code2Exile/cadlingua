"""Single place that builds the DeepL client.

The `deepl` library does not read REQUESTS_CA_BUNDLE or SSL_CERT_FILE. Behind a corporate
proxy or antivirus that re-signs TLS, every call then fails with CERTIFICATE_VERIFY_FAILED.
If one of those variables points to an existing CA bundle, it is passed to the client.
"""
from __future__ import annotations

import os
from pathlib import Path

import deepl

_CLIENT_CLS = getattr(deepl, "DeepLClient", None) or deepl.Translator  # deepl>=1.20 and 2.x


def ca_bundle() -> str | None:
    for var in ("REQUESTS_CA_BUNDLE", "SSL_CERT_FILE"):
        path = os.environ.get(var, "").strip()
        if path and Path(path).is_file():
            return path
    return None


def make_client(api_key: str | None):
    bundle = ca_bundle()
    if bundle:
        return _CLIENT_CLS(api_key, verify_ssl=bundle)
    return _CLIENT_CLS(api_key)


def translate_batch(translator, texts, **kwargs):
    """The answers for `texts`, in order: one call to DeepL. A stand-in translator gets one text at a time."""
    if isinstance(translator, _CLIENT_CLS):
        return translator.translate_text(texts, **kwargs)
    return [translator.translate_text(text, **kwargs) for text in texts]
