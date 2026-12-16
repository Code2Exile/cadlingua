"""CADlingua backend: settings read from the environment.

Env vars:
  DEEPL_API_KEY, TARGET_LANG, SOURCE_LANG, GLOSSARY_<SRC>_<TGT> (any pair, e.g. GLOSSARY_ES_DE),
  MAX_UPLOAD_MB, CORS_ORIGINS, ALLOW_UNSAFE_CORS, LOG_LEVEL, DOMAIN_PACK
  ALLOWED_HOSTS — extra host names the app may be reached by (comma separated); localhost, 127.0.0.1 and ::1 always are
  ENGINE_DEMO  — '1' = real engine + fake translator (valid DXF, labels marked [LANG]), no key needed
  ENGINE_MOCK  — '1' = offline test double (used by the test suite)
There is one mode: a tool you run yourself, for one trusted user. No login, accounts or quotas.
"""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass
import re

_GLOSSARY_ENV_RX = re.compile(r"^GLOSSARY_([A-Z]{2})_([A-Z]{2})$")


def glossary_ids_from_env(environ) -> dict:
    """DeepL glossary ids per language pair from GLOSSARY_<SRC>_<TGT> variables.

    GLOSSARY_ES_DE=abc -> {"ES-DE": "abc"}. Any pair works; empty values are ignored.
    """
    out = {}
    for key, value in environ.items():
        m = _GLOSSARY_ENV_RX.match(key)
        if m and value.strip():
            out[f"{m.group(1)}-{m.group(2)}"] = value.strip()
    return out

_logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Settings:
    # --- core ---
    deepl_api_key: str
    target_lang: str
    source_lang: str
    glossary_ids: dict
    use_mock: bool
    max_upload_mb: int
    cors_origins: list
    log_level: str
    demo: bool = False
    allowed_hosts: tuple = ()

    @classmethod
    def from_env(cls) -> "Settings":
        glossary_ids = glossary_ids_from_env(os.environ)

        cors_raw = os.environ.get("CORS_ORIGINS", "").strip()
        raw_origins = [o.strip() for o in cors_raw.split(",") if o.strip()] if cors_raw else []
        allow_unsafe = os.environ.get("ALLOW_UNSAFE_CORS", "0") == "1"
        cors_origins = []
        for o in raw_origins:
            if o == "*" and not allow_unsafe:
                _logger.warning(
                    "CORS wildcard '*' rejected. Set ALLOW_UNSAFE_CORS=1 to enable."
                )
                continue
            cors_origins.append(o)

        use_mock = os.environ.get("ENGINE_MOCK", "0") == "1"

        return cls(
            deepl_api_key=os.environ.get("DEEPL_API_KEY", ""),
            # as the engine normalises it: what start-up validates is what every request uses
            target_lang=os.environ.get("TARGET_LANG", "DE").strip().upper(),
            source_lang=os.environ.get("SOURCE_LANG", "ES"),
            glossary_ids=glossary_ids,
            use_mock=use_mock,
            max_upload_mb=int(os.environ.get("MAX_UPLOAD_MB", "50")),
            cors_origins=cors_origins,
            log_level=os.environ.get("LOG_LEVEL", "INFO").upper(),
            demo=os.environ.get("ENGINE_DEMO", "0") == "1",
            allowed_hosts=tuple(h.strip() for h in os.environ.get("ALLOWED_HOSTS", "").split(",") if h.strip()),
        )
