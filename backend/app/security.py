"""Content/security helpers.

magic-bytes: validate the uploaded file IS a DXF before the engine touches it
(extension alone is a trivial way to make the engine and DeepL work on junk).
"""
from __future__ import annotations

import re
from urllib.parse import urlsplit

# Binary DXF sentinel (rare but valid).
_DXF_BINARY_SIG = b"AutoCAD Binary DXF\r\n\x1a\x00"
# A clean DXF starts at group code 0 followed by SECTION.
_RX_REQUEST_ID = re.compile(r"^[A-Za-z0-9-]{8,64}$")


def sniff_dxf(head: bytes) -> bool:
    """True if `head` (first chunk of the upload) looks like a real DXF.

    Accept: binary-DXF signature, OR an ASCII DXF that begins (after optional
    BOM/whitespace) at group code '0' and contains a SECTION marker.
    Reject anything under 64 bytes (a valid DXF is never that small).
    """
    if not head or len(head) < 64:
        return False
    if head.startswith(_DXF_BINARY_SIG):
        return True
    sample = head[:2048].lstrip(b"\xef\xbb\xbf \t\r\n")
    return sample.startswith(b"0") and b"SECTION" in head[:2048]


def safe_request_id(incoming: str) -> str | None:
    """Return the incoming X-Request-ID only if it is safe, else None (caller
    regenerates). Guards against log injection."""
    if incoming and _RX_REQUEST_ID.match(incoming):
        return incoming
    return None


# A DeepL target such as DE, FR, EN-GB, PT-BR, ZH-HANS. Nothing else gets near a header, a file name or the engine.
_RX_TARGET_LANG = re.compile(r"^[A-Z]{2}(-[A-Z]{2,4})?$")
LOCAL_HOSTS = ("localhost", "127.0.0.1", "::1")


# DeepL takes these two only with a region as a target; the bare code is an error at the first call.
REGION_REQUIRED = {"EN": "EN-GB or EN-US", "PT": "PT-PT or PT-BR"}


def target_lang_error(value: str) -> str | None:
    """None if `value` is a usable target language; else the message to show (the 400 body, the start-up error)."""
    code = clean_target_lang(value)
    if code is None:
        return "target_lang must be a language code such as DE, FR or EN-GB."
    if code in REGION_REQUIRED:
        return f"{code} needs a region as a target language: use {REGION_REQUIRED[code]}."
    return None


def clean_target_lang(value: str) -> str | None:
    """The upper-cased language code if it has the shape of a DeepL target, else None."""
    code = (value or "").strip().upper()
    return code if _RX_TARGET_LANG.match(code) else None


def host_of_header(host_header: str) -> str:
    """The host name of a Host header value: without port, brackets of an IPv6 literal removed, lower case."""
    value = (host_header or "").strip().lower()
    if value.startswith("["):
        return value[1:value.find("]")] if "]" in value else value
    return value.rsplit(":", 1)[0] if value.count(":") == 1 else value


def host_allowed(host_header: str, extra=()) -> bool:
    """True if the Host header names this machine (localhost, 127.0.0.1, ::1) or a host the operator listed.

    Blocks DNS rebinding: a page on another name that resolves to 127.0.0.1 sends its own name as Host."""
    return host_of_header(host_header) in {*LOCAL_HOSTS, *(h.strip().lower() for h in extra)}


def origin_allowed(origin: str, extra_hosts=(), cors_origins=()) -> bool:
    """True if there is no Origin (curl, scripts), or it is this machine, a listed host or a CORS origin.

    A browser sends Origin on every cross-site POST; a web page cannot forge it. `null` (sandboxed pages,
    file://) is foreign."""
    if not origin:
        return True
    if origin in cors_origins:
        return True
    try:
        host = (urlsplit(origin).hostname or "").lower()
    except ValueError:
        return False
    return bool(host) and host in {*LOCAL_HOSTS, *(h.strip().lower() for h in extra_hosts)}
