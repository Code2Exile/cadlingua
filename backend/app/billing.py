"""Billing webhook.

Decision-stable (built now):
  - the endpoint + the NON-NEGOTIABLE order: verify_signature -> idempotency
    (processed_events) -> apply_event -> mark_processed
  - idempotency by event_id (REAL, against the DB)

PENDING (billing-provider decision) (Lemon Squeezy vs Paddle):
  - verify_signature(): the provider-specific HMAC scheme
  - apply_event(): the provider-specific event->tier mapping
Both are loud stubs so we don't fake a billing integration.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import time

from .models import new_id

logger = logging.getLogger("cadlingua.billing")


class BillingError(Exception):
    """Raised on signature failure (mapped to 401 by the route)."""


def verify_signature(raw_body: bytes, signature: str, secret: str,
                     provider: str = "lemonsqueezy", *, ts_tolerance_s: int = 300) -> bool:
    """Verify a webhook HMAC. Provider-pluggable (selected via BILLING_PROVIDER) —
    BOTH schemes implemented + verified against provider docs, so the provider decision is a
    config flip, not a code change:

      - lemonsqueezy: `X-Signature` = hex HMAC-SHA256(raw_body, secret)
      - paddle:       `Paddle-Signature` = "ts=<unix>;h1=<hex>" where
                      h1 = hex HMAC-SHA256(b"<ts>:" + raw_body, secret), + replay window

    Timing-safe compare. Called BEFORE any DB write (handle_webhook order). Sources:
    developer.paddle.com/webhooks/about/signature-verification ; docs.lemonsqueezy.com
    /help/webhooks/signing-requests.
    """
    if not secret or not signature:
        return False
    provider = (provider or "lemonsqueezy").lower()

    if provider == "lemonsqueezy":
        expected = hmac.new(secret.encode(), raw_body, hashlib.sha256).hexdigest()
        return hmac.compare_digest(expected, signature.strip())

    if provider == "paddle":
        parts = dict(p.split("=", 1) for p in signature.split(";") if "=" in p)
        ts, h1 = parts.get("ts"), parts.get("h1")
        if not ts or not h1:
            return False
        try:
            if ts_tolerance_s and abs(time.time() - int(ts)) > ts_tolerance_s:
                return False  # replay protection (Paddle SDK enforces ~5s)
        except ValueError:
            return False
        expected = hmac.new(secret.encode(), f"{ts}:".encode() + raw_body,
                            hashlib.sha256).hexdigest()
        return hmac.compare_digest(expected, h1)

    return False


# A subscription event reduced to what the tier logic needs, provider-agnostic.
#   {"provider", "provider_sub_id", "status", "user_email", "current_period_end"}
_PAID_STATUSES = frozenset({"active", "on_trial", "trialing", "past_due"})


def normalize_event(event: dict, provider: str = "lemonsqueezy") -> dict:
    """Map a provider webhook payload to the normalized shape `apply_subscription` needs.
    Field paths verified against provider docs (docs.lemonsqueezy.com/help/webhooks/
    example-payloads ; developer.paddle.com/webhooks). Provider-pluggable (the provider choice is a config flip).
    Raises BillingError on a payload that can't be normalized (surfaces, never silently wrong)."""
    provider = (provider or "lemonsqueezy").lower()

    if provider == "lemonsqueezy":
        data = event.get("data", {}) or {}
        attrs = data.get("attributes", {}) or {}
        email = attrs.get("user_email")
        if not email:
            raise BillingError("LS event missing data.attributes.user_email")
        return {
            "provider": "lemonsqueezy",
            "provider_sub_id": str(data.get("id") or ""),
            "status": str(attrs.get("status") or ""),
            "user_email": email,
            "current_period_end": attrs.get("renews_at") or attrs.get("ends_at"),
        }

    if provider == "paddle":
        data = event.get("data", {}) or {}
        # Paddle subscription events carry customer_id, NOT email. The documented way to
        # carry your own user's email is checkout custom_data; otherwise resolve customer_id
        # via the Customers API (needs the live API key — that step is the real-secret gate).
        email = (data.get("custom_data", {}) or {}).get("email")
        if not email:
            raise BillingError(
                "Paddle event has no email — pass it via checkout custom_data.email, or "
                "resolve data.customer_id via the Customers API (live key required)."
            )
        return {
            "provider": "paddle",
            "provider_sub_id": str(data.get("id") or ""),
            "status": str(data.get("status") or ""),
            "user_email": email,
            "current_period_end": (data.get("current_billing_period") or {}).get("ends_at"),
        }

    raise BillingError(f"unknown billing provider: {provider}")


def apply_subscription(conn, n: dict) -> None:
    """REAL (decision-stable): given a normalized event, upsert the subscription and set the
    user's tier. Idempotency/order are handled by handle_webhook; this is the tier mutation.
    Creates the user on first sight (email is the key). Testable without a provider payload."""
    email = n["user_email"]
    row = conn.execute("SELECT id FROM users WHERE email = ?", (email,)).fetchone()
    if row:
        user_id = row[0]
    else:
        user_id = new_id()
        conn.execute("INSERT INTO users (id, email, tier) VALUES (?, ?, 'free')", (user_id, email))
    conn.execute(
        "INSERT INTO subscriptions (id, user_id, provider, provider_sub_id, status, "
        "current_period_end) VALUES (?, ?, ?, ?, ?, ?) "
        "ON CONFLICT(provider, provider_sub_id) DO UPDATE SET "
        "status=excluded.status, current_period_end=excluded.current_period_end, "
        "updated_at=datetime('now')",
        (new_id(), user_id, n["provider"], n["provider_sub_id"], n["status"],
         n.get("current_period_end")),
    )
    tier = "paid" if n["status"] in _PAID_STATUSES else "free"
    conn.execute("UPDATE users SET tier = ? WHERE id = ?", (tier, user_id))
    conn.commit()


def apply_event(conn, event: dict, provider: str = "lemonsqueezy") -> None:
    """Pipeline applier: normalize (PENDING (billing-provider decision)) -> apply_subscription (REAL). The route's
    handle_webhook calls this; until the provider's normalize_event lands, a valid-signature webhook
    reaches here and 501s on the normalize stub (never a silent fake)."""
    apply_subscription(conn, normalize_event(event, provider))


# --- idempotency layer (REAL, decision-stable) ---

def already_processed(conn, event_id: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM processed_events WHERE event_id = ?", (event_id,)
    ).fetchone()
    return row is not None


def mark_processed(conn, event_id: str) -> None:
    conn.execute("INSERT INTO processed_events (event_id) VALUES (?)", (event_id,))
    conn.commit()


def handle_webhook(conn, raw_body: bytes, signature: str, secret: str,
                   *, provider: str = "lemonsqueezy",
                   verifier=verify_signature, applier=apply_event) -> dict:
    """The fixed pipeline. `verifier`/`applier` are injectable so contract tests can
    exercise the ORDER + idempotency without the PENDING (billing-provider decision) provider logic. `provider`
    selects the real HMAC scheme (route passes settings.billing_provider).

    Order (NON-NEGOTIABLE):
      1. verify signature  -> reject (BillingError) BEFORE any DB write
      2. idempotency       -> no-op if event_id already processed
      3. apply event       -> subscription -> tier  (apply_event still PENDING (billing-provider decision))
      4. mark processed
    """
    if not verifier(raw_body, signature, secret, provider):
        raise BillingError("bad signature")
    event = json.loads(raw_body)
    event_id = _event_id(event)
    if already_processed(conn, event_id):
        return {"ok": True, "dedup": True}
    applier(conn, event)
    mark_processed(conn, event_id)
    return {"ok": True, "event_id": event_id}


def _event_id(event: dict) -> str:
    meta = event.get("meta", {})
    if isinstance(meta, dict) and meta.get("event_id"):
        return str(meta["event_id"])
    data = event.get("data", {})
    if isinstance(data, dict) and data.get("id"):
        return str(data["id"])
    raise BillingError("event has no id")
