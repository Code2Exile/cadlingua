"""Auth contract.

Decision-stable here:
  - the User shape
  - the current_user() FastAPI dependency signature + insertion point
  - the dev-mode injection (offline tests)

PENDING (free-identity decision) (free identity): the REAL identity resolution — JWT verify + the
anon-vs-email logic + the daily-cap numbers. That body is a loud stub, NOT a
half-built fake, so we never "build on smoke".
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from dataclasses import dataclass

from fastapi import Depends, HTTPException, Request

from .models import new_id

# First-party cookie the hosted frontend sets for anonymous free users.
ANON_COOKIE = "cadlingua_id"


@dataclass
class User:
    id: str                 # uuid (registered) or "anon:<hash>" (anonymous free)
    tenant_id: str | None
    tier: str               # "free" | "paid"
    glossary_id: str | None
    email: str | None


def anon_ident(request: Request) -> str:
    """Stable-ish anonymous id = hash(cookie + client IP). Cookie is first-party,
    set by the frontend. IP alone is never used (NAT/VPN). DESIGN is stable;
    the cap NUMBERS that consume it are PENDING (free-identity decision)."""
    cookie = request.cookies.get(ANON_COOKIE, "")
    ip = request.client.host if request.client else ""
    h = hashlib.sha256(f"{cookie}|{ip}".encode()).hexdigest()[:16]
    return f"anon:{h}"


def verify_supabase_jwt(token: str, secret: str) -> dict | None:
    """Verify an HS256 JWT (Supabase access token) and return its claims, or None.

    Manual HS256 (no external dep): the signature is base64url(HMAC-SHA256(
    "<header>.<payload>", secret)). Supabase signs access tokens HS256 with the
    project's JWT secret; claims carry `sub` (user uuid), `email`, `exp`.
    """
    if not secret or not token or token.count(".") != 2:
        return None
    header_b64, payload_b64, sig_b64 = token.split(".")
    expected = base64.urlsafe_b64encode(
        hmac.new(secret.encode(), f"{header_b64}.{payload_b64}".encode(), hashlib.sha256).digest()
    ).rstrip(b"=").decode()
    if not hmac.compare_digest(expected, sig_b64):
        return None
    try:
        pad = "=" * (-len(payload_b64) % 4)
        payload = json.loads(base64.urlsafe_b64decode(payload_b64 + pad))
    except Exception:
        return None
    exp = payload.get("exp")
    if exp is not None:
        try:
            if time.time() > float(exp):
                return None
        except (TypeError, ValueError):
            return None
    return payload


def _resolve_registered_user(db, sub: str | None, email: str | None) -> User:
    """Look up (or first-login-create) a registered user; resolve tier + tenant glossary."""
    row = None
    if email:
        row = db.execute(
            "SELECT id, tenant_id, tier, email FROM users WHERE email = ?", (email,)
        ).fetchone()
    if row is None and sub:
        row = db.execute(
            "SELECT id, tenant_id, tier, email FROM users WHERE id = ?", (sub,)
        ).fetchone()
    if row is None:
        uid = sub or new_id()
        db.execute("INSERT OR IGNORE INTO users (id, email, tier) VALUES (?, ?, 'free')",
                   (uid, email))
        db.commit()
        return User(id=uid, tenant_id=None, tier="free", glossary_id=None, email=email)
    uid, tenant_id, tier, em = row
    glossary_id = None
    if tenant_id:
        g = db.execute("SELECT glossary_id FROM tenants WHERE id = ?", (tenant_id,)).fetchone()
        glossary_id = g[0] if g else None
    return User(id=uid, tenant_id=tenant_id, tier=tier, glossary_id=glossary_id, email=em)


async def current_user(request: Request) -> User:
    """Resolve the caller. Inserted as Depends on /api/translate BEFORE quota.

    Resolution order:
      1. Dev inject (AUTH_DEV=1 / ENGINE_MOCK=1) — offline test harness, no JWT.
      1b. SELF_HOSTED=1 — single local user, no cap.
      2. Registered user — `Authorization: Bearer <supabase JWT>` (IMPLEMENTED).
      3. Free user — PENDING (free-identity decision) (anon cookie+IP vs email, and cap numbers).
    """
    settings = request.app.state.settings

    if settings.auth_dev:
        if settings.dev_tier == "paid":
            return User(id="dev-paid", tenant_id="dev-tenant", tier="paid",
                        glossary_id="dev-glossary", email="dev@local")
        return User(id="dev-free", tenant_id=None, tier="free",
                    glossary_id=None, email=None)

    if getattr(settings, "self_hosted", False):
        # Self-hosted: one trusted local user. No identity, no daily cap. Glossaries
        # come from the GLOSSARY_* environment variables (per language pair).
        return User(id="local", tenant_id=None, tier="paid", glossary_id=None, email=None)

    # --- registered path (IMPLEMENTED): verify the Supabase JWT, resolve from DB ---
    headers = getattr(request, "headers", None)
    auth_header = headers.get("Authorization", "") if headers else ""
    if auth_header.startswith("Bearer ") and settings.supabase_jwt_secret:
        claims = verify_supabase_jwt(auth_header[7:].strip(), settings.supabase_jwt_secret)
        if claims is None:
            raise HTTPException(401, "Invalid or expired token.")
        return _resolve_registered_user(
            request.app.state.db, claims.get("sub"), claims.get("email"))

    # --- free path: PENDING (free-identity decision) ---
    # The anon-vs-email choice + cap numbers are a genuine product decision (and 
    # test_free_identity_is_gated asserts this stays a loud stub until the free-identity decision is made).
    raise NotImplementedError(
        "Real FREE identity resolution is PENDING on the free-identity decision (anon cookie+IP vs email, "
        "and the cap numbers). Registered (Bearer JWT) users ARE resolved above. "
        "For a personal install use SELF_HOSTED=1. See docs/ROADMAP.md."
    )


def require_paid(user: "User" = Depends(current_user)) -> "User":
    """Dependency for paid-only routes. 401/403 when not paid. (Decision-stable;
    the real tier source is `subscriptions`, set by the billing webhook.)"""
    if user.tier != "paid":
        raise HTTPException(403, "Paid subscription required.")
    return user
