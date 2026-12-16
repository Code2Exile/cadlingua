"""One-line, actionable messages for a missing or rejected DeepL key.

Used by the CLI and the web service before any translation, so a user without a valid key
gets a single sentence telling them what is missing and where to put it, not a traceback.
"""
from __future__ import annotations

from typing import Any

WHERE = (
    "Set DEEPL_API_KEY as an environment variable, or put it in .env and start the web app "
    "with `--env-file .env`; the CLI also accepts --api-key."
)
MISSING = "DEEPL_API_KEY is not set. " + WHERE + " To check the pipeline without translating, use ENGINE_DEMO=1."
REJECTED = "DeepL rejected the API key in DEEPL_API_KEY (authorization failed). " + WHERE


def key_problem(api_key: str | None, client: Any = None) -> str | None:
    """Return a one-line message if the key is missing or DeepL rejects it, else None.

    Only an authorization failure blocks. Network or TLS problems return None, so a flaky
    connection does not stop the service from starting; those surface per file instead.
    `client` lets tests inject a fake DeepL client.
    """
    if not (api_key or "").strip():
        return MISSING
    try:
        import deepl
    except ImportError:  # pragma: no cover - deepl is a hard dependency
        return None
    try:
        if client is None:
            from .deepl_client import make_client
            client = make_client(api_key)
        client.get_usage()
    except deepl.AuthorizationException:
        return REJECTED
    except Exception:
        return None
    return None
