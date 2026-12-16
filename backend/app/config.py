"""CADlingua open-source backend — config loader.

Settings.from_env (same frozen-dataclass + env pattern) with the
SaaS fields the seams need. New fields are decision-stable (their VALUES may be
gated on the open identity and billing decisions, but the fields themselves are not).

Env vars (core + hosted-service):
  --- core ---
  DEEPL_API_KEY, TARGET_LANG, SOURCE_LANG, GLOSSARY_<SRC>_<TGT> (any pair, e.g. GLOSSARY_ES_DE),
  ENGINE_MOCK, MAX_UPLOAD_MB, CORS_ORIGINS, ALLOW_UNSAFE_CORS,
  REQUEST_TIMEOUT_S, LOG_LEVEL
  --- open-source SaaS additions ---
  DATABASE_URL        — Postgres DSN in prod; empty/"sqlite://..." → sqlite (test/dev)
  REDIS_URL           — empty = PG-backed counter; set = Redis swap
  FREE_DAILY_LIMIT    — daily cap for free tier (default 5)         [free-identity decision sets it]
  FREE_ANON_LIMIT     — cap for anonymous (no email) free user      [free-identity decision sets it]
  AUTH_DEV            — '1' to inject a dev user (offline tests)
  ENGINE_DEMO         — '1' = real engine + fake translator (valid DXF, labels marked [LANG])
  SELF_HOSTED         — '1' = single local user, no daily cap (run it on your own machine/server)
  DEV_TIER            — 'free'|'paid' for the dev user (default free)
  SUPABASE_JWT_SECRET, SUPABASE_URL, SUPABASE_ANON_KEY  — auth (real flow PENDING (free-identity decision))
  BILLING_PROVIDER    — 'lemonsqueezy' (baseline) | 'paddle'        [billing-provider decision]
  LS_WEBHOOK_SECRET, LS_API_KEY                          — billing (verify PENDING (billing-provider decision))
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
    request_timeout_s: int
    log_level: str
    # --- SaaS additions ---
    database_url: str
    redis_url: str
    free_daily_limit: int
    free_anon_limit: int
    auth_dev: bool
    dev_tier: str
    supabase_jwt_secret: str
    supabase_url: str
    supabase_anon_key: str
    billing_provider: str
    ls_webhook_secret: str
    ls_api_key: str
    self_hosted: bool = False
    demo: bool = False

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
        # AUTH_DEV defaults ON when ENGINE_MOCK is on, so the offline test harness
        # never needs a real JWT (the gated real-identity flow is an open decision).
        auth_dev = os.environ.get("AUTH_DEV", "1" if use_mock else "0") == "1"

        return cls(
            deepl_api_key=os.environ.get("DEEPL_API_KEY", ""),
            target_lang=os.environ.get("TARGET_LANG", "DE"),
            source_lang=os.environ.get("SOURCE_LANG", "ES"),
            glossary_ids=glossary_ids,
            use_mock=use_mock,
            max_upload_mb=int(os.environ.get("MAX_UPLOAD_MB", "50")),
            cors_origins=cors_origins,
            request_timeout_s=int(os.environ.get("REQUEST_TIMEOUT_S", "600")),
            log_level=os.environ.get("LOG_LEVEL", "INFO").upper(),
            database_url=os.environ.get("DATABASE_URL", ""),
            redis_url=os.environ.get("REDIS_URL", ""),
            free_daily_limit=int(os.environ.get("FREE_DAILY_LIMIT", "5")),
            free_anon_limit=int(os.environ.get("FREE_ANON_LIMIT", "5")),
            auth_dev=auth_dev,
            self_hosted=os.environ.get("SELF_HOSTED", "0") == "1",
            demo=os.environ.get("ENGINE_DEMO", "0") == "1",
            dev_tier=os.environ.get("DEV_TIER", "free"),
            supabase_jwt_secret=os.environ.get("SUPABASE_JWT_SECRET", ""),
            supabase_url=os.environ.get("SUPABASE_URL", ""),
            supabase_anon_key=os.environ.get("SUPABASE_ANON_KEY", ""),
            billing_provider=os.environ.get("BILLING_PROVIDER", "lemonsqueezy"),
            ls_webhook_secret=os.environ.get("LS_WEBHOOK_SECRET", ""),
            ls_api_key=os.environ.get("LS_API_KEY", ""),
        )
