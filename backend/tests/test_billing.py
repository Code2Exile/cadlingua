"""Billing webhook contract: order (reject-before-DB) + idempotency.

The provider-specific verify/apply are PENDING (billing-provider decision); the contract tests inject fakes
to exercise the ORDER and idempotency without that gated logic.

Runs via pytest OR directly:  python tests/test_billing.py
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.db import get_conn, init_schema     # noqa: E402
from app import billing                       # noqa: E402

RAW = b'{"meta":{"event_id":"evt_1"},"data":{"id":"sub_123"}}'


def _db():
    conn = get_conn()
    init_schema(conn)
    return conn


def test_bad_signature_rejects_before_db():
    db = _db()
    try:
        billing.handle_webhook(db, RAW, "sig", "secret", verifier=lambda *a: False)
        raise AssertionError("expected BillingError on bad signature")
    except billing.BillingError:
        pass
    # NOTHING written to DB
    n = db.execute("SELECT COUNT(*) FROM processed_events").fetchone()[0]
    assert n == 0, "bad-signature webhook wrote to DB (must reject BEFORE any write)"


def test_idempotent_event():
    db = _db()
    calls = {"n": 0}

    def applier(conn, event):
        calls["n"] += 1

    r1 = billing.handle_webhook(db, RAW, "sig", "secret",
                                verifier=lambda *a: True, applier=applier)
    r2 = billing.handle_webhook(db, RAW, "sig", "secret",
                                verifier=lambda *a: True, applier=applier)
    assert r1.get("event_id") == "evt_1"
    assert r2.get("dedup") is True, "duplicate event must be a no-op"
    assert calls["n"] == 1, "apply_event ran twice for the same event_id"
    n = db.execute("SELECT COUNT(*) FROM processed_events").fetchone()[0]
    assert n == 1


def test_order_verify_runs_before_apply():
    """If verify fails, apply must never run (order is non-negotiable)."""
    db = _db()
    applied = {"n": 0}

    def applier(conn, event):
        applied["n"] += 1

    try:
        billing.handle_webhook(db, RAW, "sig", "secret",
                               verifier=lambda *a: False, applier=applier)
    except billing.BillingError:
        pass
    assert applied["n"] == 0, "apply ran despite failed signature — order violated"


import hashlib as _hashlib
import hmac as _hmac
import time as _time


def test_verify_signature_lemonsqueezy():
    secret = "whsec_test"
    good = _hmac.new(secret.encode(), RAW, _hashlib.sha256).hexdigest()
    assert billing.verify_signature(RAW, good, secret, "lemonsqueezy") is True
    assert billing.verify_signature(RAW, "deadbeef", secret, "lemonsqueezy") is False
    assert billing.verify_signature(RAW, good, "wrong-secret", "lemonsqueezy") is False
    assert billing.verify_signature(RAW, good, "", "lemonsqueezy") is False


def test_verify_signature_paddle():
    secret = "pdl_ntfset_test"
    ts = str(int(_time.time()))
    h1 = _hmac.new(secret.encode(), f"{ts}:".encode() + RAW, _hashlib.sha256).hexdigest()
    sig = f"ts={ts};h1={h1}"
    assert billing.verify_signature(RAW, sig, secret, "paddle") is True
    assert billing.verify_signature(RAW + b"tamper", sig, secret, "paddle") is False
    stale = f"ts={int(_time.time()) - 10_000};h1={h1}"
    assert billing.verify_signature(RAW, stale, secret, "paddle") is False  # replay window
    assert billing.verify_signature(RAW, "garbage", secret, "paddle") is False


def test_apply_subscription_tier_mutation():
    db = _db()
    n = {"provider": "paddle", "provider_sub_id": "sub_X", "status": "active",
         "user_email": "a@b.com", "current_period_end": None}
    billing.apply_subscription(db, n)
    assert db.execute("SELECT tier FROM users WHERE email=?", ("a@b.com",)).fetchone()[0] == "paid"
    # cancellation downgrades; re-applying the same sub upserts (no duplicate row)
    billing.apply_subscription(db, dict(n, status="cancelled"))
    assert db.execute("SELECT tier FROM users WHERE email=?", ("a@b.com",)).fetchone()[0] == "free"
    cnt = db.execute("SELECT COUNT(*) FROM subscriptions WHERE provider_sub_id='sub_X'").fetchone()[0]
    assert cnt == 1, "subscription must upsert, not duplicate"


def test_normalize_event_lemonsqueezy():
    ev = {"meta": {"event_name": "subscription_created"},
          "data": {"type": "subscriptions", "id": "123",
                   "attributes": {"status": "active", "user_email": "x@y.com",
                                  "renews_at": "2026-07-01T00:00:00Z"}}}
    n = billing.normalize_event(ev, "lemonsqueezy")
    assert n == {"provider": "lemonsqueezy", "provider_sub_id": "123", "status": "active",
                 "user_email": "x@y.com", "current_period_end": "2026-07-01T00:00:00Z"}, n
    # missing email surfaces (never silently wrong)
    try:
        billing.normalize_event({"data": {"id": "1", "attributes": {"status": "active"}}}, "lemonsqueezy")
        raise AssertionError("expected BillingError on missing email")
    except billing.BillingError:
        pass


def test_normalize_event_paddle():
    ev = {"event_type": "subscription.updated",
          "data": {"id": "sub_1", "status": "active", "custom_data": {"email": "p@q.com"},
                   "current_billing_period": {"ends_at": "2026-07-01T00:00:00Z"}}}
    n = billing.normalize_event(ev, "paddle")
    assert n["provider_sub_id"] == "sub_1" and n["user_email"] == "p@q.com" and n["status"] == "active"
    # Paddle without custom_data email surfaces the real limitation
    try:
        billing.normalize_event({"data": {"id": "sub_2", "status": "active"}}, "paddle")
        raise AssertionError("expected BillingError when Paddle email is absent")
    except billing.BillingError:
        pass


def test_billing_pipeline_end_to_end():
    """Real verify -> normalize -> apply -> tier, no fakes (LS, the config default)."""
    db = _db()
    secret = "whsec_e2e"
    raw = b'{"meta":{"event_id":"evt_e2e"},"data":{"id":"s9","attributes":{"status":"active","user_email":"e@e.com"}}}'
    sig = _hmac.new(secret.encode(), raw, _hashlib.sha256).hexdigest()
    r = billing.handle_webhook(db, raw, sig, secret, provider="lemonsqueezy")
    assert r.get("event_id") == "evt_e2e", r
    assert db.execute("SELECT tier FROM users WHERE email=?", ("e@e.com",)).fetchone()[0] == "paid"


if __name__ == "__main__":
    import traceback
    tests = [
        ("bad signature rejects before DB", test_bad_signature_rejects_before_db),
        ("idempotent event", test_idempotent_event),
        ("verify before apply", test_order_verify_runs_before_apply),
        ("verify_signature lemonsqueezy", test_verify_signature_lemonsqueezy),
        ("verify_signature paddle", test_verify_signature_paddle),
        ("apply_subscription tier mutation", test_apply_subscription_tier_mutation),
        ("normalize_event lemonsqueezy", test_normalize_event_lemonsqueezy),
        ("normalize_event paddle", test_normalize_event_paddle),
        ("billing pipeline end-to-end", test_billing_pipeline_end_to_end),
    ]
    passed = failed = 0
    for name, fn in tests:
        try:
            fn()
            print(f"  [PASS] {name}")
            passed += 1
        except Exception as e:
            print(f"  [FAIL] {name}: {e}")
            traceback.print_exc(limit=2)
            failed += 1
    print(f"\nbilling tests: {passed}/{passed+failed} passed.")
    sys.exit(0 if failed == 0 else 1)
