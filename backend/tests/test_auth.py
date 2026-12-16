"""Auth contract: dev-mode inject works; real identity is PENDING (free-identity decision) (loud stub).

Runs via pytest OR directly:  python tests/test_auth.py
"""
from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.config import Settings        # noqa: E402
from app.auth import current_user, User  # noqa: E402


class _State:
    pass


class _App:
    def __init__(self, settings):
        self.state = _State()
        self.state.settings = settings


class _Req:
    def __init__(self, app):
        self.app = app
        self.cookies = {}
        self.client = None


def _settings(**env) -> Settings:
    old = {k: os.environ.get(k) for k in env}
    os.environ.update({k: str(v) for k, v in env.items()})
    try:
        return Settings.from_env()
    finally:
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def test_dev_inject_free():
    s = _settings(ENGINE_MOCK="1", DEV_TIER="free")
    u = asyncio.run(current_user(_Req(_App(s))))
    assert isinstance(u, User)
    assert u.tier == "free"
    assert u.glossary_id is None


def test_dev_inject_paid():
    s = _settings(ENGINE_MOCK="1", DEV_TIER="paid")
    u = asyncio.run(current_user(_Req(_App(s))))
    assert u.tier == "paid"
    assert u.glossary_id == "dev-glossary"


def test_free_identity_is_gated():
    """The FREE path (anon-vs-email, open decision) stays a loud stub — never a silent fake-prod user.
    (No Authorization header → free path.)"""
    s = _settings(ENGINE_MOCK="0", AUTH_DEV="0")
    try:
        asyncio.run(current_user(_Req(_App(s))))
        raise AssertionError("expected NotImplementedError (free identity gated on free identity)")
    except NotImplementedError:
        pass


# --- registered (Bearer JWT) path: IMPLEMENTED ---
import base64 as _b64
import hashlib as _hashlib
import hmac as _hmac
import json as _json
import time as _time

from app.db import get_conn, init_schema  # noqa: E402


def _make_jwt(secret: str, claims: dict) -> str:
    def b(d: bytes) -> str:
        return _b64.urlsafe_b64encode(d).rstrip(b"=").decode()
    h = b(_json.dumps({"alg": "HS256", "typ": "JWT"}).encode())
    p = b(_json.dumps(claims).encode())
    sig = b(_hmac.new(secret.encode(), f"{h}.{p}".encode(), _hashlib.sha256).digest())
    return f"{h}.{p}.{sig}"


class _ReqH:
    def __init__(self, app, headers):
        self.app = app
        self.headers = headers
        self.cookies = {}
        self.client = None


def _app_with_db(**env):
    s = _settings(ENGINE_MOCK="0", AUTH_DEV="0", SUPABASE_JWT_SECRET="jwtsecret", **env)
    app = _App(s)
    db = get_conn()
    init_schema(db)
    app.state.db = db
    return app, db


def test_jwt_registered_user_first_login():
    app, _ = _app_with_db()
    tok = _make_jwt("jwtsecret", {"sub": "u1", "email": "reg@x.com", "exp": int(_time.time()) + 3600})
    u = asyncio.run(current_user(_ReqH(app, {"Authorization": f"Bearer {tok}"})))
    assert u.email == "reg@x.com" and u.tier == "free", u


def test_jwt_paid_user_with_tenant_glossary():
    app, db = _app_with_db()
    db.execute("INSERT INTO tenants (id, name, glossary_id) VALUES ('t1','Acme','gl-acme')")
    db.execute("INSERT INTO users (id, email, tenant_id, tier) VALUES ('u2','paid@x.com','t1','paid')")
    db.commit()
    tok = _make_jwt("jwtsecret", {"sub": "u2", "email": "paid@x.com", "exp": int(_time.time()) + 3600})
    u = asyncio.run(current_user(_ReqH(app, {"Authorization": f"Bearer {tok}"})))
    assert u.tier == "paid" and u.glossary_id == "gl-acme", u


def test_jwt_bad_signature_401():
    from fastapi import HTTPException
    app, _ = _app_with_db()
    bad = _make_jwt("WRONG-SECRET", {"sub": "u1", "email": "reg@x.com", "exp": int(_time.time()) + 3600})
    try:
        asyncio.run(current_user(_ReqH(app, {"Authorization": f"Bearer {bad}"})))
        raise AssertionError("expected 401 on bad signature")
    except HTTPException as e:
        assert e.status_code == 401


def test_jwt_expired_401():
    from fastapi import HTTPException
    app, _ = _app_with_db()
    old = _make_jwt("jwtsecret", {"sub": "u1", "email": "reg@x.com", "exp": int(_time.time()) - 10})
    try:
        asyncio.run(current_user(_ReqH(app, {"Authorization": f"Bearer {old}"})))
        raise AssertionError("expected 401 on expired token")
    except HTTPException as e:
        assert e.status_code == 401


if __name__ == "__main__":
    import traceback
    tests = [
        ("dev inject free", test_dev_inject_free),
        ("dev inject paid", test_dev_inject_paid),
        ("free identity gated on free identity", test_free_identity_is_gated),
        ("jwt registered first login", test_jwt_registered_user_first_login),
        ("jwt paid user + tenant glossary", test_jwt_paid_user_with_tenant_glossary),
        ("jwt bad signature 401", test_jwt_bad_signature_401),
        ("jwt expired 401", test_jwt_expired_401),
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
    print(f"\nauth tests: {passed}/{passed+failed} passed.")
    sys.exit(0 if failed == 0 else 1)
