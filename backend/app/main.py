"""CADlingua open-source backend — FastAPI app.

A tool you run yourself: one trusted local user, no login, no accounts. Request-id middleware (with a
well-formed id check), JSON logging, security headers (CSP, HSTS, nosniff) on every response, a refusal of
write requests from another origin or host, content check of the upload (DXF magic bytes) before anything
is allocated, an asyncio.Lock + run_in_threadpool around the engine, a consistent error shape. The engine is
per-call and stateless via engine_iface.

The upload size limit (413) is checked while the body is read: an oversize file is received first. There is
no request timeout yet; see docs/ROADMAP.md.
"""
from __future__ import annotations

import asyncio
import json
import logging
import shutil
import tempfile
import time
import uuid
from pathlib import Path
from typing import Awaitable, Callable

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from starlette.background import BackgroundTask
from starlette.middleware.base import BaseHTTPMiddleware

from app.config import Settings
from app.engine_iface import build_engine, capability_summary
from app import security

# Report surface of /api/translate: label counts by state and a verdict, from the manifest.
from app.engine_iface import approvals_from_sheet, manifest_bundle, public_manifest, report_headers

try:
    from cadlingua import __version__ as APP_VERSION   # the engine package owns the version
    from cadlingua.manifest import is_settled
except ImportError as _exc:                             # not installed: say what to run, once
    raise RuntimeError(
        "The cadlingua package is not installed in this Python environment. "
        "From the repository run: pip install \".[web]\"") from _exc

settings = Settings.from_env()
_target_problem = security.target_lang_error(settings.target_lang)
if _target_problem:        # the default target must work too: refuse to start rather than fail at the first drawing
    raise RuntimeError(f"TARGET_LANG={settings.target_lang!r}: {_target_problem}")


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
                  "upload_filename", "folder_contents"):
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
def _apply_security_headers(response, rid: str) -> None:
    """Set the request id and the browser security headers on EVERY response, errors included."""
    response.headers["X-Request-ID"] = rid
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    response.headers.setdefault("X-Frame-Options", "DENY")
    # CSP + HSTS for public exposure.
    response.headers.setdefault(
        "Content-Security-Policy",
        "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
        "script-src 'self'; connect-src 'self'; frame-ancestors 'none'")
    response.headers.setdefault(
        "Strict-Transport-Security", "max-age=63072000; includeSubDomains")


_SAFE_METHODS = ("GET", "HEAD", "OPTIONS")


def _refuse_foreign_write(request: Request) -> str | None:
    """Why a state-changing request is refused, or None if it may go on.

    There is no login: the only thing between a web page open in the user's browser and the engine (which
    spends the user's DeepL quota) is that the request must come from this machine. A cross-site form needs no
    preflight, so the browser's own `Origin` header is checked, and the `Host` header against DNS rebinding."""
    if request.method in _SAFE_METHODS:
        return None
    if not security.host_allowed(request.headers.get("host", ""), settings.allowed_hosts):
        return ("This host name is not allowed. Reach the app as localhost or 127.0.0.1, "
                "or list the name in ALLOWED_HOSTS.")
    if not security.origin_allowed(request.headers.get("origin", ""), settings.allowed_hosts,
                                   settings.cors_origins):
        return "Requests from another web origin are refused. List the host in ALLOWED_HOSTS if it is yours."
    return None


class RequestContextMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next: Callable[[Request], Awaitable]):
        # only trust an incoming X-Request-ID if it's well-formed,
        # else regenerate (log-injection guard).
        rid = security.safe_request_id(request.headers.get("X-Request-ID", "")) or uuid.uuid4().hex
        request.state.request_id = rid
        t0 = time.perf_counter()
        refusal = _refuse_foreign_write(request)
        if refusal:
            logger.info("request-refused", extra={"request_id": rid, "route": request.url.path,
                                                  "status_code": 403})
            error = JSONResponse({"error": refusal, "request_id": rid}, status_code=403)
            _apply_security_headers(error, rid)
            return error
        try:
            response = await call_next(request)
        except Exception:
            logger.exception("unhandled-exception",
                             extra={"request_id": rid, "route": request.url.path})
            error = JSONResponse({"error": "internal server error", "request_id": rid},
                                 status_code=500)
            _apply_security_headers(error, rid)
            return error
        dur_ms = int((time.perf_counter() - t0) * 1000)
        _apply_security_headers(response, rid)
        logger.info("request", extra={"request_id": rid, "route": request.url.path,
                                       "status_code": response.status_code, "duration_ms": dur_ms})
        return response


# --------------------------------------------------------------------------- app
app = FastAPI(title="cadlingua", version=APP_VERSION,
              docs_url=None, redoc_url=None, openapi_url=None)
app.state.settings = settings
app.state.engine = engine

if settings.cors_origins:
    app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins,
                       allow_methods=["GET", "POST"], allow_headers=["*"], max_age=600)
app.add_middleware(RequestContextMiddleware)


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


def _run_translation(in_path: Path, out_path: Path, target_lang: str, approved: dict | None = None):
    """Stateless per-call: no singleton mutation. Glossaries come from the GLOSSARY_<SRC>_<TGT>
    settings the engine was built with."""
    extra = {"approved": approved} if approved else {}
    return engine.translate_document(in_path, out_path, target_lang=target_lang, **extra)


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
            "limits": {"max_upload_mb": settings.max_upload_mb}}


@app.post("/api/translate")
async def translate(
    request: Request,
    file: UploadFile = File(...),
    target_lang: str = Form(default=""),
    require_complete: bool = Form(default=False),
    review: UploadFile | None = File(default=None),     # the filled-in Excel sheet of an earlier translation
):
    rid = request.state.request_id
    fname = (file.filename or "").lower()
    if not fname.endswith(".dxf"):
        # DXF only in the web service. DWG needs a separately licensed converter.
        raise HTTPException(415, "Only .dxf files are accepted.")

    if target_lang.strip():
        problem = security.target_lang_error(target_lang)
        if problem:
            raise HTTPException(400, problem)
        effective_target = security.clean_target_lang(target_lang)
    else:
        effective_target = settings.target_lang

    max_bytes = settings.max_upload_mb * 1024 * 1024
    # content (magic-bytes) check BEFORE allocating a tempdir / touching
    # the engine — a junk .dxf would make the engine and DeepL work for nothing.
    head = await file.read(1024 * 1024)
    if not security.sniff_dxf(head):
        raise HTTPException(415, "Not a valid DXF file.")

    tmpdir = Path(tempfile.mkdtemp(prefix="cadlingua_"))
    handed_over = False     # True once the download response owns the folder and removes it afterwards
    try:
        in_path = tmpdir / "input.dxf"
        out_path = tmpdir / "output.dxf"
        received = await _write_head_then_stream(file, in_path, head, max_bytes)
        if received == 0:
            raise HTTPException(400, "Empty file.")

        approved = None
        if review is not None and review.filename:
            if not review.filename.lower().endswith(".xlsx"):
                raise HTTPException(415, "The reviewed sheet must be an .xlsx file.")
            sheet_path = tmpdir / "review.xlsx"
            await _write_head_then_stream(review, sheet_path, b"", max_bytes)
            approved = await run_in_threadpool(approvals_from_sheet, sheet_path, review.filename, effective_target,
                                               demo=getattr(engine, "mock_mode", False))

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
                    _run_translation, in_path, out_path, effective_target, approved
                )
        except HTTPException:
            raise
        except Exception as e:
            logger.exception("translate.engine_crash",
                             extra={"request_id": rid, "upload_filename": file.filename})
            # The cause stays in the server log (with the request id); the client gets no internals.
            raise HTTPException(500, f"Translation failed. See the server log for request {rid}.") from e
        dur_ms = int((time.perf_counter() - t0) * 1000)

        if not out_path.exists():
            # The engine returned without an error and without the drawing. Log what the folder
            # holds, so the cause can be found from the request id; the client gets no paths.
            logger.error("translate.no_output_file",
                         extra={"request_id": rid, "upload_filename": file.filename,
                                "folder_contents": sorted(p.name for p in tmpdir.iterdir())})
            raise HTTPException(500, f"The engine produced no output file. "
                                     f"See the server log for request {rid}.")

        def _cleanup():
            shutil.rmtree(tmpdir, ignore_errors=True)

        safe_stem = Path(file.filename or "drawing").stem.replace("/", "_").replace("\\", "_")
        download_stem = f"{safe_stem}_{effective_target}"
        # The manifest goes out without the server's temporary folder (it holds the user's system name).
        counters["manifest"] = public_manifest(
            counters.get("manifest"), upload_name=file.filename or "input.dxf",
            download_name=f"{download_stem}.dxf", server_dir=tmpdir)
        # Report surface: label counts by state (X-Labels-*), a verdict (X-Coverage) and the result
        # of the checks run before delivery (X-Validation). No percentage. See report_headers.
        headers = {
            **report_headers(counters),
            "X-Target-Lang": effective_target,
            "X-Duration-Ms": str(dur_ms),
        }
        if getattr(engine, "mock_mode", False):
            headers["X-Mock-Translation"] = "true"
        status_code = 200
        if require_complete:
            # Same rule as `cadlingua --require-complete`. The drawing is still the body: 409 only keeps
            # a script from taking it for a finished translation (422 means nothing was delivered).
            settled = is_settled(headers["X-Coverage"], headers["X-Validation"])
            headers["X-Require-Complete"] = "met" if settled else "not_met"
            status_code = 200 if settled else 409
        if (wanted := request.query_params.get("manifest")) in ("zip", "review"):
            # The drawing plus its per-label manifest (one record per label) in one download.
            bundle = await run_in_threadpool(manifest_bundle, out_path, counters.get("manifest"), download_stem,
                                             sheet=wanted == "review")
            response = FileResponse(str(bundle), status_code=status_code, filename=f"{download_stem}.zip",
                                    media_type="application/zip",
                                    background=BackgroundTask(_cleanup), headers=headers)
        else:
            response = FileResponse(str(out_path), status_code=status_code, filename=f"{download_stem}.dxf",
                                    media_type="application/octet-stream",
                                    background=BackgroundTask(_cleanup), headers=headers)
        handed_over = True
        return response
    finally:
        if not handed_over:
            shutil.rmtree(tmpdir, ignore_errors=True)


# --------------------------------------------------------------------------- error shape (+ patch)
@app.exception_handler(HTTPException)
async def http_handler(request: Request, exc: HTTPException):
    rid = getattr(request.state, "request_id", "-")
    # Merge exc.headers so headers such as Retry-After survive on error responses.
    headers = {"X-Request-ID": rid, **(exc.headers or {})}
    return JSONResponse({"error": exc.detail, "request_id": rid},
                        status_code=exc.status_code, headers=headers)
