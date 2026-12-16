"""CADlingua open-source backend — FastAPI app.

Core: request-id middleware, JSON
logging, asyncio.Lock + run_in_threadpool, chunked-streamed upload with early
413, consistent error shape. Adds the SaaS seams as dependencies:
    Depends(current_user)        — auth.py
    Depends(enforce_daily_quota) — this file + quota.py
    POST /api/billing/webhook    — billing.py
Engine is per-call & stateless via engine_iface ; real engine not wired by default.

Deferred to the hardening phase: magic-bytes, CSP/HSTS,
request-id sanitize, real request timeout. See docs/ROADMAP.md.
"""
from __future__ import annotations

import asyncio
import datetime as _dt
import json
import logging
import shutil
import tempfile
import time
import uuid
from pathlib import Path
from typing import Awaitable, Callable

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from starlette.background import BackgroundTask
from starlette.middleware.base import BaseHTTPMiddleware

from app.config import Settings
from app.auth import User, current_user
from app.db import get_conn, init_schema
from app.engine_iface import build_engine, capability_summary
from app import quota
from app import billing
from app import security

# Telemetry surface: import the CANONICAL engine telemetry
# (pure, ezdxf-only, no key) instead of duplicating the completeness formula.
# Path-guarded until the engine is vendored as a package ;
# the doc-scan fields (proxy/anon/gdt) arrive when the real engine returns them.
import sys as _sys
try:
    _ENGINE_DIR = Path(__file__).resolve().parents[2] / "engine"
    if str(_ENGINE_DIR) not in _sys.path:
        _sys.path.insert(0, str(_ENGINE_DIR))
    from cadlingua.telemetry import completeness as _completeness
except Exception:  # pragma: no cover - engine not importable yet
    def _completeness(t: int, f: int, p: int, a: int) -> float:
        d = t + f + p + a
        return round(t / d, 4) if d > 0 else 1.0

APP_VERSION = "0.1.0"

settings = Settings.from_env()


# --------------------------------------------------------------------------- logging
class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "ts": self.formatTime(record, "%Y-%m-%dT%H:%M:%S%z"),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        for k in ("request_id", "route", "status_code", "duration_ms",
                  "translated_count", "skipped_count", "failed_count",
                  "upload_filename", "tier"):
            v = getattr(record, k, None)
            if v is not None:
                payload[k] = v
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False)


def _setup_logging(level: str) -> None:
    root = logging.getLogger()
    root.setLevel(getattr(logging, level, logging.INFO))
    for h in root.handlers[:]:
        root.removeHandler(h)
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())
    root.addHandler(handler)
    logging.getLogger("uvicorn.access").setLevel(logging.WARNING)
    logging.getLogger("httpx").setLevel(logging.WARNING)  # quiet TestClient request logs


_setup_logging(settings.log_level)
logger = logging.getLogger("cadlingua")

try:
    engine = build_engine(settings)
except RuntimeError as exc:
    # Missing or rejected DeepL key: one clear line instead of a traceback.
    raise SystemExit(f"ERROR: {exc}") from None
# "demo": real engine, fake translator (ENGINE_DEMO=1) · "mock": offline test double · "deepl": real.
if getattr(engine, "demo", False):
    ENGINE_TAG = "demo, no translation"
elif getattr(engine, "mock_mode", False):
    ENGINE_TAG = "mock"
else:
    ENGINE_TAG = "deepl"
_engine_lock = asyncio.Lock()
START_TS = time.time()


# --------------------------------------------------------------------------- middleware
class RequestContextMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next: Callable[[Request], Awaitable]):
        # only trust an incoming X-Request-ID if it's well-formed,
        # else regenerate (log-injection guard).
        rid = security.safe_request_id(request.headers.get("X-Request-ID", "")) or uuid.uuid4().hex
        request.state.request_id = rid
        t0 = time.perf_counter()
        try:
            response = await call_next(request)
        except Exception:
            logger.exception("unhandled-exception",
                             extra={"request_id": rid, "route": request.url.path})
            return JSONResponse({"error": "internal server error", "request_id": rid},
                                status_code=500, headers={"X-Request-ID": rid})
        dur_ms = int((time.perf_counter() - t0) * 1000)
        response.headers["X-Request-ID"] = rid
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault("X-Frame-Options", "DENY")
        # CSP + HSTS for public exposure. connect-src includes Supabase
        # (auth); widen for the MoR checkout origin when the billing provider is chosen.
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
            "script-src 'self'; connect-src 'self' https://*.supabase.co; frame-ancestors 'none'")
        response.headers.setdefault(
            "Strict-Transport-Security", "max-age=63072000; includeSubDomains")
        logger.info("request", extra={"request_id": rid, "route": request.url.path,
                                       "status_code": response.status_code, "duration_ms": dur_ms})
        return response


# --------------------------------------------------------------------------- app
app = FastAPI(title="cadlingua", version=APP_VERSION,
              docs_url=None, redoc_url=None, openapi_url=None)
app.state.settings = settings
app.state.engine = engine

# DB: contract phase = sqlite (one shared connection on app.state). Prod = Postgres.
_db = get_conn(settings.database_url)
init_schema(_db)
app.state.db = _db

if settings.cors_origins:
    app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins,
                       allow_methods=["GET", "POST"], allow_headers=["*"], max_age=600)
app.add_middleware(RequestContextMiddleware)


# --------------------------------------------------------------------------- quota seam
def _secs_to_midnight_utc() -> int:
    now = _dt.datetime.now(_dt.timezone.utc)
    tomorrow = (now + _dt.timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return max(1, int((tomorrow - now).total_seconds()))


async def enforce_daily_quota(request: Request, user: User = Depends(current_user)) -> None:
    """runs BEFORE the upload stream. Paid bypasses; free is capped.

    PENDING (free-identity decision): the anon-vs-email identity split and the exact cap numbers. Here we
    use settings.free_daily_limit and user.id as the identity key.
    """
    if user.tier == "paid":
        return
    db = request.app.state.db
    st = request.app.state.settings
    ident = user.id  # PENDING (free-identity decision): real anon(cookie+IP) vs email split
    n = quota.incr(db, ident, quota.today_utc())
    if n > st.free_daily_limit:
        raise HTTPException(
            429, "Daily free limit reached.",
            headers={"Retry-After": str(_secs_to_midnight_utc()),
                     "X-RateLimit-Limit": str(st.free_daily_limit),
                     "X-RateLimit-Remaining": "0"},
        )


# --------------------------------------------------------------------------- upload helper
async def _stream_upload_to_path(file: UploadFile, dest: Path, max_bytes: int) -> int:
    chunk_size = 1024 * 1024
    total = 0
    with dest.open("wb") as fh:
        while True:
            chunk = await file.read(chunk_size)
            if not chunk:
                break
            total += len(chunk)
            if total > max_bytes:
                fh.close()
                try:
                    dest.unlink()
                except OSError:
                    pass
                raise HTTPException(413, f"File exceeds {max_bytes // (1024 * 1024)} MB limit.")
            fh.write(chunk)
    return total


async def _write_head_then_stream(file: UploadFile, dest: Path, head: bytes, max_bytes: int) -> int:
    """Write the already-read first chunk, then stream the rest with early-413.
    (The first chunk was consumed for magic-bytes validation before the tempdir.)"""
    total = len(head)
    if total > max_bytes:
        raise HTTPException(413, f"File exceeds {max_bytes // (1024 * 1024)} MB limit.")
    with dest.open("wb") as fh:
        fh.write(head)
        while True:
            chunk = await file.read(1024 * 1024)
            if not chunk:
                break
            total += len(chunk)
            if total > max_bytes:
                fh.close()
                try:
                    dest.unlink()
                except OSError:
                    pass
                raise HTTPException(413, f"File exceeds {max_bytes // (1024 * 1024)} MB limit.")
            fh.write(chunk)
    return total


def _run_translation(in_path: Path, out_path: Path, target_lang: str, glossary_id: str | None):
    """Stateless per-call : no singleton mutation. Engine satisfies the
    TranslatorEngine Protocol."""
    return engine.translate_document(in_path, out_path,
                                     target_lang=target_lang, glossary_id=glossary_id)


# --------------------------------------------------------------------------- routes
_INDEX_HTML = Path(__file__).resolve().parent / "static" / "index.html"


@app.get("/")
async def index():
    """Upload page. Its script is a separate file: the CSP forbids inline scripts."""
    return FileResponse(str(_INDEX_HTML), media_type="text/html")


@app.get("/static/app.js")
async def index_js():
    return FileResponse(str(_INDEX_HTML.with_name("app.js")), media_type="text/javascript")


@app.get("/api/version")
async def version():
    return {"version": APP_VERSION, "engine_tag": ENGINE_TAG}


@app.get("/api/health")
async def health():
    caps = capability_summary(engine)
    return {"status": "ok", "version": APP_VERSION, "engine_tag": ENGINE_TAG,
            "uptime_s": int(time.time() - START_TS),
            "mock_mode": caps.get("mock_mode", False), "capabilities": caps,
            "limits": {"max_upload_mb": settings.max_upload_mb,
                       "free_daily_limit": settings.free_daily_limit}}


@app.post("/api/translate")
async def translate(
    request: Request,
    file: UploadFile = File(...),
    target_lang: str = Form(default=""),
    user: User = Depends(current_user),          # first
    _q: None = Depends(enforce_daily_quota),      # before stream
):
    rid = request.state.request_id
    fname = (file.filename or "").lower()
    if not fname.endswith(".dxf"):
        # DXF only in the web service. DWG needs a separately licensed converter.
        raise HTTPException(415, "Only .dxf files are accepted.")

    max_bytes = settings.max_upload_mb * 1024 * 1024
    # content (magic-bytes) check BEFORE allocating a tempdir / touching
    # the engine — junk .dxf is a free-tier CPU/DeepL abuse vector.
    head = await file.read(1024 * 1024)
    if not security.sniff_dxf(head):
        raise HTTPException(415, "Not a valid DXF file.")

    tmpdir = Path(tempfile.mkdtemp(prefix="cadlingua_"))
    in_path = tmpdir / "input.dxf"
    out_path = tmpdir / "output.dxf"
    try:
        received = await _write_head_then_stream(file, in_path, head, max_bytes)
    except HTTPException:
        shutil.rmtree(tmpdir, ignore_errors=True)
        raise
    if received == 0:
        shutil.rmtree(tmpdir, ignore_errors=True)
        raise HTTPException(400, "Empty file.")

    effective_target = target_lang.upper().strip() if target_lang else settings.target_lang
    t0 = time.perf_counter()
    # TIMEOUT FOOTGUN (deferred fork, NOT implemented as a fake wait_for):
    # asyncio.wait_for() here would abort the await but NOT kill the threadpool
    # thread, which keeps running the engine and would corrupt the next request's
    # state. HARD enforcement needs a killable subprocess (ProcessPoolExecutor);
    # the MVP alternative is a watchdog that restarts the process. Decision =
    # deploy/hardening phase. Until then: no timeout wrapper here (see docs/ROADMAP.md).
    try:
        async with _engine_lock:
            counters = await run_in_threadpool(
                _run_translation, in_path, out_path, effective_target, user.glossary_id
            )
    except HTTPException:
        shutil.rmtree(tmpdir, ignore_errors=True)
        raise
    except Exception as e:
        shutil.rmtree(tmpdir, ignore_errors=True)
        logger.exception("translate.engine_crash",
                         extra={"request_id": rid, "upload_filename": file.filename})
        raise HTTPException(500, f"Engine error: {e}") from e
    dur_ms = int((time.perf_counter() - t0) * 1000)

    if not out_path.exists():
        shutil.rmtree(tmpdir, ignore_errors=True)
        raise HTTPException(500, "Engine produced no output file.")

    def _cleanup():
        shutil.rmtree(tmpdir, ignore_errors=True)

    safe_stem = Path(file.filename or "drawing").stem.replace("/", "_").replace("\\", "_")
    # Telemetry surface: thread the trust counters out to the UI.
    # The mock engine returns translated/skipped/failed only; RealEngineAdapter also
    # returns the doc-scan fields (proxy/anon/gdt) from telemetry.scan_doc.
    _translated = int(counters.get("translated_count", 0))
    _skipped = int(counters.get("skipped_count", 0))
    _failed = int(counters.get("failed_count", 0))
    _proxy = int(counters.get("proxy_entity_count", 0))
    _anon = int(counters.get("anonymous_block_text_count", 0))
    _gdt = int(counters.get("gdt_lossy_count", 0))
    _silent = bool(_failed or _proxy or _anon or _gdt)
    headers = {
        "X-Translated-Count": str(_translated),
        "X-Skipped-Count": str(_skipped),
        "X-Failed-Count": str(_failed),
        "X-Proxy-Entity-Count": str(_proxy),
        "X-Anon-Block-Count": str(_anon),
        "X-Gdt-Lossy-Count": str(_gdt),
        "X-Completeness": str(_completeness(_translated, _failed, _proxy, _anon)),
        "X-Any-Silent-Risk": "true" if _silent else "false",
        "X-Target-Lang": effective_target,
        "X-Duration-Ms": str(dur_ms),
        "X-Glossary-Id": str(user.glossary_id),   # proves per-call routing 
    }
    if getattr(engine, "mock_mode", False):
        headers["X-Mock-Translation"] = "true"
    return FileResponse(str(out_path), filename=f"{safe_stem}_{effective_target}.dxf",
                        media_type="application/octet-stream",
                        background=BackgroundTask(_cleanup), headers=headers)


@app.post("/api/billing/webhook")
async def billing_webhook(request: Request):
    """Billing webhook. Order: verify -> idempotent -> apply -> mark. verify/apply are
    PENDING (billing-provider decision) (provider HMAC + event mapping) → surfaced as 501, NEVER a silent 200."""
    raw = await request.body()
    sig = request.headers.get("X-Signature", "")
    st = request.app.state.settings
    db = request.app.state.db
    try:
        return billing.handle_webhook(db, raw, sig, st.ls_webhook_secret)
    except billing.BillingError as e:
        raise HTTPException(401, f"Webhook rejected: {e}")
    except NotImplementedError as e:
        raise HTTPException(501, f"Billing PENDING (billing-provider decision): {e}")


# --------------------------------------------------------------------------- error shape (+ patch)
@app.exception_handler(HTTPException)
async def http_handler(request: Request, exc: HTTPException):
    rid = getattr(request.state, "request_id", "-")
    #  PATCH: merge exc.headers so 429 Retry-After / X-RateLimit-* survive.
    # (the original dropped exc.headers — only set X-Request-ID.)
    headers = {"X-Request-ID": rid, **(exc.headers or {})}
    return JSONResponse({"error": exc.detail, "request_id": rid},
                        status_code=exc.status_code, headers=headers)
