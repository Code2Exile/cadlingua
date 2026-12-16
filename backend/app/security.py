"""Content/security helpers.

magic-bytes: validate the uploaded file IS a DXF before the engine touches it
(extension alone is a trivial CPU/DeepL-abuse vector on the free tier).
"""
from __future__ import annotations

import re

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
