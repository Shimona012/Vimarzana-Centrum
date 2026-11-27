"""
vimarzana_centrum / api.py
==========================
Full pipeline: ingest -> investigate -> generate -> save -> return

Endpoints
---------
GET  /                      Main investigative UI (index.html)
GET  /wattback              Alternate FX UI (index_wattback_fx.html)
GET  /config/public         Runtime public web config (never secrets)
GET  /health                Service & dependency health status
POST /analyze               Analyze text, URL(s), or YouTube link
POST /analyze/file          Analyze uploaded document/image/audio/video (max 25MB)
POST /transcribe            Transcribe audio/video before investigation (max 25MB)
GET  /history               List past cases for current user
GET  /history/stats         Summary stats for current user
GET  /history/{id}          Reopen a specific case owned by current user
DELETE /history/{id}        Delete a case owned by current user
POST /history/{id}/share    Toggle public read-only sharing for an owned case
GET  /share/{id}            Read-only view of an explicitly shared public case
POST /reanalyze/{id}        Re-run pipeline on saved case
GET  /export/{id}           Download PDF dossier
GET  /export/{id}/debug     PDF diagnostic status

Run:
    uvicorn api:app --reload --port 8000
"""

import asyncio
import datetime
import os
import re
import secrets
import threading
import traceback
from pathlib import Path
from contextlib import asynccontextmanager
from fastapi import FastAPI, UploadFile, File, Query, Request
from fastapi.responses import JSONResponse, Response, FileResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from dotenv import load_dotenv
from slowapi import Limiter
from slowapi.util import get_remote_address
from slowapi.errors import RateLimitExceeded

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent
APP_VERSION = "13.14.0"
MAX_FILE_BYTES = 25 * 1024 * 1024  # 25MB upload limit
_CASE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{3,64}$")
_EMAIL_RE = re.compile(r"^[^@\s]{1,100}@[^@\s]{1,100}\.[^@\s]{2,24}$")


def _client_key(request: Request) -> str:
    """Resolve client IP for rate limiting, respecting reverse-proxy X-Forwarded-For."""
    xff = request.headers.get("X-Forwarded-For", "").strip()
    if xff:
        last_ip = xff.split(",")[-1].strip()
        if last_ip:
            return last_ip
    return get_remote_address(request)


limiter = Limiter(key_func=_client_key, default_limits=["200/hour"])

from ingestion import ingest, ingest_youtube, _is_youtube
from case_generator import generate_case_file
from investigation import investigate_claims
from image_fetcher import fetch_exhibit_images
from history import (
    init_db, save_case, list_cases, get_case, get_public_case,
    set_case_public, delete_case, get_stats, save_contact_message,
)
from pdf_export import export_pdf
from multi_source import detect_multi_source, ingest_multi
from groq_client import MissingAPIKeyError, RateLimitError, scrub_secrets
from auth import get_current_user, _firebase_ready, _COOKIE_SESSION_RE
from demo_case import DEMO_CASE_ID, get_demo_case


def _safe_error_msg(exc: Exception, fallback: str = "Internal server error.") -> str:
    msg = scrub_secrets(str(exc)).strip()
    return msg[:400] if msg else fallback


def _valid_case_id(case_id: str) -> bool:
    return bool(case_id and _CASE_ID_RE.match(case_id))


def _sanitize_case_response(case_dict: dict) -> dict:
    """Return a clean client-facing case dictionary without internal user/source metadata."""
    return {k: v for k, v in case_dict.items() if k not in ("_user_id", "_source_text")}


@asynccontextmanager
async def lifespan(app: FastAPI):
    await asyncio.to_thread(init_db)
    yield


disable_docs = os.getenv("DISABLE_OPENAPI_DOCS", "").strip().lower() in ("1", "true", "yes")
app = FastAPI(
    title="Vimarzana Centrum",
    version=APP_VERSION,
    lifespan=lifespan,
    docs_url=None if disable_docs else "/docs",
    redoc_url=None if disable_docs else "/redoc",
    openapi_url=None if disable_docs else "/openapi.json",
)

MAX_DAILY_USER_INVESTIGATIONS = int(os.getenv("MAX_DAILY_USER_INVESTIGATIONS", "25"))
MAX_DAILY_GLOBAL_INVESTIGATIONS = int(os.getenv("MAX_DAILY_GLOBAL_INVESTIGATIONS", "250"))
_quota_lock = threading.Lock()
_quota_date = ""
_quota_global = 0
_quota_by_user: dict[str, int] = {}


def _seconds_until_utc_midnight() -> int:
    now = datetime.datetime.now(datetime.timezone.utc)
    tomorrow = (now + datetime.timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return max(60, int((tomorrow - now).total_seconds()))


def _check_daily_quota(user_uid: str) -> JSONResponse | None:
    """Enforce per-session and global daily investigation caps to protect AI budget."""
    global _quota_date, _quota_global
    today = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d")
    user_cap = int(os.getenv("MAX_DAILY_USER_INVESTIGATIONS", str(MAX_DAILY_USER_INVESTIGATIONS)))
    global_cap = int(os.getenv("MAX_DAILY_GLOBAL_INVESTIGATIONS", str(MAX_DAILY_GLOBAL_INVESTIGATIONS)))
    with _quota_lock:
        if _quota_date != today:
            _quota_date = today
            _quota_global = 0
            _quota_by_user.clear()
        used_user = _quota_by_user.get(user_uid, 0)
        if used_user >= user_cap:
            retry = _seconds_until_utc_midnight()
            return JSONResponse(
                status_code=429,
                content={"error": f"Daily investigation limit ({user_cap}/day) reached for this session. Please try again later.", "retry_after_seconds": retry},
                headers={"Retry-After": str(retry)},
            )
        if _quota_global >= global_cap:
            retry = _seconds_until_utc_midnight()
            return JSONResponse(
                status_code=429,
                content={"error": "Daily service capacity reached. Please try again tomorrow.", "retry_after_seconds": retry},
                headers={"Retry-After": str(retry)},
            )
        _quota_by_user[user_uid] = used_user + 1
        _quota_global += 1
    return None


async def _custom_rate_limit_handler(request: Request, exc: RateLimitExceeded):
    return JSONResponse(
        status_code=429,
        content={"error": "Too many requests. Please wait about 60 seconds before trying again.", "retry_after_seconds": 60},
        headers={"Retry-After": "60"},
    )


app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _custom_rate_limit_handler)

allowed_origins_env = os.getenv("ALLOWED_ORIGINS", "*")
origins = [o.strip() for o in allowed_origins_env.split(",") if o.strip()] or ["*"]
is_wildcard_cors = "*" in origins
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=not is_wildcard_cors,
    allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-Local-User", "X-Local-Session"],
)


@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    raw_sid = request.cookies.get("vimarzana_sid", "").strip()
    has_valid_sid = bool(raw_sid and _COOKIE_SESSION_RE.match(raw_sid))
    response = await call_next(request)
    if not has_valid_sid:
        new_sid = secrets.token_urlsafe(24)
        is_https = request.url.scheme == "https" or request.headers.get("x-forwarded-proto", "").lower() == "https"
        response.set_cookie(
            key="vimarzana_sid",
            value=new_sid,
            max_age=365 * 86400,
            httponly=True,
            samesite="lax",
            secure=is_https,
            path="/",
        )
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("Permissions-Policy", "camera=(), geolocation=(), microphone=(self)")
    response.headers.setdefault(
        "Content-Security-Policy",
        "frame-ancestors 'none'; base-uri 'self'; object-src 'none'",
    )
    return response


# ── frontend & static assets ──────────────────────────────────────────────────

@app.get("/")
async def root():
    index_path = BASE_DIR / "index.html"
    if index_path.exists():
        return FileResponse(index_path, media_type="text/html")
    return {"message": "Vimarzana Centrum API is active"}


@app.get("/wattback")
async def serve_wattback_fx_ui():
    """Serve the experimental WattBack-inspired animation UI."""
    index_path = BASE_DIR / "index_wattback_fx.html"
    if index_path.exists():
        return FileResponse(index_path, media_type="text/html")
    return JSONResponse(status_code=404, content={"error": "WattBack UI not found."})


@app.get("/logo1.png")
@app.get("/LOGO1.PNG")
@app.get("/favicon.ico")
async def get_logo1():
    for name in ("LOGO1.PNG", "logo1.png", "LOGO1.png"):
        p = BASE_DIR / name
        if p.exists():
            return FileResponse(p, media_type="image/png")
    return JSONResponse(status_code=404, content={"error": "Logo 1 not found."})


@app.get("/logo2.png")
@app.get("/LOGO2.PNG")
async def get_logo2():
    for name in ("LOGO2.PNG", "logo2.png", "LOGO2.png"):
        p = BASE_DIR / name
        if p.exists():
            return FileResponse(p, media_type="image/png")
    return JSONResponse(status_code=404, content={"error": "Logo 2 not found."})


@app.get("/config/public")
@limiter.limit("60/minute")
async def public_config(request: Request):
    """Return runtime public Firebase web configuration (only if explicitly set in env)."""
    web_key = os.getenv("FIREBASE_WEB_API_KEY", "").strip()
    if not web_key:
        return JSONResponse(content={"configured": False, "firebase": None})
    return JSONResponse(content={
        "configured": True,
        "firebase": {
            "apiKey":            web_key,
            "authDomain":        os.getenv("FIREBASE_WEB_AUTH_DOMAIN", ""),
            "projectId":         os.getenv("FIREBASE_WEB_PROJECT_ID", ""),
            "storageBucket":     os.getenv("FIREBASE_WEB_STORAGE_BUCKET", ""),
            "messagingSenderId": os.getenv("FIREBASE_WEB_MESSAGING_SENDER_ID", ""),
            "appId":             os.getenv("FIREBASE_WEB_APP_ID", ""),
        },
    })


@app.get("/health")
def health():
    tavily_set = bool(os.getenv("TAVILY_API_KEY"))
    groq_set   = bool(os.getenv("GROQ_API_KEY"))
    fb_ready   = _firebase_ready()
    strict     = os.getenv("REQUIRE_FIREBASE_AUTH", "").strip().lower() in ("1", "true", "yes")
    auth_mode  = "firebase_strict" if (fb_ready and strict) else ("firebase" if fb_ready else "local_bypass")
    return {
        "status":    "ok",
        "groq":      "configured" if groq_set   else "MISSING — set GROQ_API_KEY",
        "tavily":    "configured" if tavily_set else "optional — set TAVILY_API_KEY for real evidence",
        "firebase":  "connected"  if fb_ready   else "not configured (using SQLite fallback)",
        "auth_mode": auth_mode,
    }


@app.get("/demo")
@limiter.limit("60/minute")
async def demo_case(request: Request):
    """Return a hardcoded sample case dossier with zero external API usage."""
    return JSONResponse(content=get_demo_case())


# ── full pipeline ─────────────────────────────────────────────────────────────

def _run_pipeline_sync(
    text: str,
    source_type: str,
    source_label: str,
    user_id: str = "local-user",
    case_id_override: str | None = None,
    preserve_public: bool = False,
) -> dict:
    """
    Synchronous pipeline executed inside a worker thread via asyncio.to_thread.
    """
    case = generate_case_file(
        text         = text,
        source_type  = source_type,
        source_label = source_label,
    )
    case_dict = case.to_dict()
    if case_id_override:
        case_dict["case_id"] = case_id_override
    if preserve_public:
        case_dict["is_public"] = True

    # store original source text server-side so re-analysis can replay without re-ingestion
    case_dict["_source_text"]  = text[:50000]
    case_dict["_source_type"]  = source_type
    case_dict["_source_label"] = source_label
    case_dict["_user_id"]      = user_id

    # Step 2: real web evidence (Tavily)
    if os.getenv("TAVILY_API_KEY"):
        invest_result = investigate_claims(
            claims         = case_dict["claims"],
            dominant_topic = case_dict["dominant_topic"],
        )
        if not invest_result["error"] and invest_result["evidence"]:
            real_urls = {e["source_url"] for e in invest_result["evidence"]}
            ai_only   = [e for e in case_dict["evidence"]
                         if e.get("source_url", "#") not in real_urls]
            merged = invest_result["evidence"] + ai_only
            case_dict["evidence"] = merged[:10]
            for i, ev in enumerate(case_dict["evidence"]):
                ev["id"] = f"ev_{i+1:03d}"
            case_dict["search_meta"] = invest_result["search_meta"]

    # Step 3: real images
    if case_dict.get("photos"):
        all_entities = []
        for claim in case_dict.get("claims", []):
            all_entities.extend(claim.get("entities", []))
        seen_ents = set()
        unique_entities = []
        for e in all_entities:
            if e not in seen_ents:
                seen_ents.add(e)
                unique_entities.append(e)

        enriched = fetch_exhibit_images(
            photos         = case_dict["photos"],
            dominant_topic = case_dict["dominant_topic"],
            subject        = case_dict.get("subject", ""),
            entities       = unique_entities[:8],
        )
        case_dict["photos"] = enriched

    # Step 4: save to history
    save_case(case_dict, user_id)

    return case_dict


async def _run_pipeline(
    text: str,
    source_type: str,
    source_label: str,
    user_id: str = "local-user",
    case_id_override: str | None = None,
    preserve_public: bool = False,
) -> dict:
    return await asyncio.to_thread(
        _run_pipeline_sync,
        text,
        source_type,
        source_label,
        user_id,
        case_id_override,
        preserve_public,
    )


# ── endpoints ─────────────────────────────────────────────────────────────────

class TextRequest(BaseModel):
    source: str = Field(..., max_length=100_000)


@app.post("/analyze")
@limiter.limit("10/minute")
async def analyze_text(req: TextRequest, request: Request):
    try:
        user = await get_current_user(request)
    except Exception as e:
        return getattr(e, "response", JSONResponse(status_code=401, content={"error": "Authentication failed."}))
    source = req.source.strip()
    if not source:
        return JSONResponse(status_code=400, content={"error": "Empty input."})
    if detect_multi_source(source):
        ingested = await asyncio.to_thread(ingest_multi, source)
    elif _is_youtube(source):
        ingested = await asyncio.to_thread(ingest_youtube, source)
    else:
        ingested = await asyncio.to_thread(ingest, source)
    if ingested["error"]:
        return JSONResponse(status_code=422, content={"error": ingested["error"]})
    quota_err = _check_daily_quota(user["uid"])
    if quota_err is not None:
        return quota_err
    try:
        result = await _run_pipeline(
            text         = ingested["text"],
            source_type  = ingested["source_type"],
            source_label = ingested["source_label"],
            user_id      = user["uid"],
        )
        if ingested.get("sources"):
            result["multi_sources"] = [
                {"label": s.get("source_label", ""), "type": s.get("source_type", "")}
                for s in ingested["sources"]
            ]
            await asyncio.to_thread(save_case, result, user["uid"])
        return JSONResponse(content=_sanitize_case_response(result))
    except MissingAPIKeyError as e:
        return JSONResponse(status_code=503, content={"error": _safe_error_msg(e)})
    except RateLimitError as e:
        return JSONResponse(status_code=429, content={"error": _safe_error_msg(e)})
    except Exception as e:
        return JSONResponse(status_code=500, content={"error": _safe_error_msg(e)})


async def _read_bounded_upload(file: UploadFile) -> tuple[bytes | None, JSONResponse | None]:
    """Read upload in chunks, aborting early with 413 if it exceeds MAX_FILE_BYTES."""
    chunks = []
    total = 0
    while True:
        chunk = await file.read(1024 * 1024)
        if not chunk:
            break
        total += len(chunk)
        if total > MAX_FILE_BYTES:
            return None, JSONResponse(status_code=413, content={"error": "File exceeds 25MB limit."})
        chunks.append(chunk)
    data = b"".join(chunks)
    if not data:
        return None, JSONResponse(status_code=422, content={"error": "Uploaded file is empty."})
    return data, None


@app.post("/transcribe")
@limiter.limit("20/minute")
async def transcribe_audio_file(request: Request, file: UploadFile = File(...)):
    """Transcribe audio or video before investigation so user can review and edit."""
    try:
        await get_current_user(request)
    except Exception as e:
        return getattr(e, "response", JSONResponse(status_code=401, content={"error": "Authentication failed."}))

    data, err_resp = await _read_bounded_upload(file)
    if err_resp is not None:
        return err_resp

    ingest_timeout = float(os.getenv("INGEST_TIMEOUT_SECONDS", "60"))
    try:
        ingested = await asyncio.wait_for(
            asyncio.to_thread(ingest, data, source_type="file", filename=file.filename or ""),
            timeout=ingest_timeout,
        )
    except asyncio.TimeoutError:
        return JSONResponse(status_code=422, content={"error": "File processing timed out. Please upload a smaller or clearer file."})
    if ingested["error"]:
        return JSONResponse(status_code=422, content={"error": ingested["error"]})
    return JSONResponse(content={
        "text":         ingested["text"],
        "source_label": file.filename or "audio",
        "source_type":  ingested.get("source_type", "audio"),
    })


@app.post("/analyze/file")
@limiter.limit("10/minute")
async def analyze_file(request: Request, file: UploadFile = File(...)):
    try:
        user = await get_current_user(request)
    except Exception as e:
        return getattr(e, "response", JSONResponse(status_code=401, content={"error": "Authentication failed."}))

    data, err_resp = await _read_bounded_upload(file)
    if err_resp is not None:
        return err_resp

    ingest_timeout = float(os.getenv("INGEST_TIMEOUT_SECONDS", "60"))
    try:
        ingested = await asyncio.wait_for(
            asyncio.to_thread(ingest, data, source_type="file", filename=file.filename or ""),
            timeout=ingest_timeout,
        )
    except asyncio.TimeoutError:
        return JSONResponse(status_code=422, content={"error": "File processing timed out. Please upload a smaller or clearer file."})
    if ingested["error"]:
        return JSONResponse(status_code=422, content={"error": ingested["error"]})
    quota_err = _check_daily_quota(user["uid"])
    if quota_err is not None:
        return quota_err
    try:
        result = await _run_pipeline(
            text         = ingested["text"],
            source_type  = ingested["source_type"],
            source_label = ingested["source_label"] or file.filename or "Uploaded file",
            user_id      = user["uid"],
        )
        return JSONResponse(content=_sanitize_case_response(result))
    except MissingAPIKeyError as e:
        return JSONResponse(status_code=503, content={"error": _safe_error_msg(e)})
    except RateLimitError as e:
        return JSONResponse(status_code=429, content={"error": _safe_error_msg(e)})
    except Exception as e:
        return JSONResponse(status_code=500, content={"error": _safe_error_msg(e)})


# ── PDF export ────────────────────────────────────────────────────────────────

@app.get("/export/{case_id}/debug")
@limiter.limit("10/minute")
async def export_case_pdf_debug(case_id: str, request: Request):
    try:
        user = await get_current_user(request)
    except Exception as e:
        return getattr(e, "response", JSONResponse(status_code=401, content={"error": "Authentication failed."}))
    if not _valid_case_id(case_id):
        return JSONResponse(status_code=400, content={"error": "Invalid case ID format."})
    case = get_demo_case() if case_id == DEMO_CASE_ID else await asyncio.to_thread(get_case, case_id, user["uid"])
    if not case:
        return JSONResponse(status_code=404, content={"error": f"Case {case_id} not found."})
    try:
        pdf_bytes = await asyncio.to_thread(export_pdf, case)
        return JSONResponse(content={"ok": True, "size_bytes": len(pdf_bytes)})
    except Exception as e:
        payload = {"ok": False, "error": _safe_error_msg(e)}
        if os.getenv("ENABLE_DEBUG_TRACEBACK", "").strip().lower() == "true":
            payload["traceback"] = scrub_secrets(traceback.format_exc())
        return JSONResponse(status_code=500, content=payload)


@app.get("/export/{case_id}")
@limiter.limit("30/minute")
async def export_case_pdf(case_id: str, request: Request):
    try:
        user = await get_current_user(request)
    except Exception as e:
        return getattr(e, "response", JSONResponse(status_code=401, content={"error": "Authentication failed."}))
    if not _valid_case_id(case_id):
        return JSONResponse(status_code=400, content={"error": "Invalid case ID format."})
    case = get_demo_case() if case_id == DEMO_CASE_ID else await asyncio.to_thread(get_case, case_id, user["uid"])
    if not case:
        return JSONResponse(status_code=404, content={"error": f"Case {case_id} not found."})
    try:
        pdf_bytes = await asyncio.to_thread(export_pdf, case)
        filename  = f"vimarzana-{case_id}.pdf"
        return Response(
            content    = pdf_bytes,
            media_type = "application/pdf",
            headers    = {
                "Content-Disposition": f'attachment; filename="{filename}"',
                "Content-Length":      str(len(pdf_bytes)),
            },
        )
    except Exception as e:
        return JSONResponse(status_code=500, content={"error": f"PDF export failed: {_safe_error_msg(e)}"})


# ── shareable case links ──────────────────────────────────────────────────────

class ShareRequest(BaseModel):
    is_public: bool = True


@app.post("/history/{case_id}/share")
@limiter.limit("30/minute")
async def share_case(case_id: str, req: ShareRequest, request: Request):
    try:
        user = await get_current_user(request)
    except Exception as e:
        return getattr(e, "response", JSONResponse(status_code=401, content={"error": "Authentication failed."}))
    if not _valid_case_id(case_id):
        return JSONResponse(status_code=400, content={"error": "Invalid case ID format."})
    ok = await asyncio.to_thread(set_case_public, case_id, req.is_public, user["uid"])
    if not ok:
        return JSONResponse(status_code=404, content={"error": f"Case {case_id} not found."})
    return JSONResponse(content={"case_id": case_id, "is_public": req.is_public, "share_path": f"/share/{case_id}"})


@app.get("/share/{case_id}")
@limiter.limit("60/minute")
async def get_shared_case(case_id: str, request: Request):
    if not _valid_case_id(case_id):
        return JSONResponse(status_code=400, content={"error": "Invalid case ID format."})
    case = await asyncio.to_thread(get_public_case, case_id)
    if not case:
        return JSONResponse(status_code=404, content={"error": f"Case {case_id} not found or is private."})
    return JSONResponse(content=_sanitize_case_response(case))


# ── history endpoints ─────────────────────────────────────────────────────────

@app.get("/history")
@limiter.limit("60/minute")
async def history_list(
    request:  Request,
    limit:    int        = Query(20, ge=1, le=100),
    offset:   int        = Query(0,  ge=0),
    category: str | None = Query(None, max_length=60),
    search:   str | None = Query(None, max_length=120),
):
    try:
        user = await get_current_user(request)
    except Exception as e:
        return getattr(e, "response", JSONResponse(status_code=401, content={"error": "Authentication failed."}))
    data = await asyncio.to_thread(
        list_cases,
        limit=limit, offset=offset,
        category=category, search=search,
        user_id=user["uid"],
    )
    return JSONResponse(content=data)


@app.get("/history/stats")
@limiter.limit("60/minute")
async def history_stats(request: Request):
    try:
        user = await get_current_user(request)
    except Exception as e:
        return getattr(e, "response", JSONResponse(status_code=401, content={"error": "Authentication failed."}))
    stats = await asyncio.to_thread(get_stats, user["uid"])
    return JSONResponse(content=stats)


class ContactRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    email: str = Field(..., min_length=3, max_length=200)
    category: str = Field("General", max_length=60)
    message: str = Field(..., min_length=1, max_length=4000)
    website: str = Field("", max_length=200)


@app.post("/contact")
@limiter.limit("5/minute")
async def submit_contact(req: ContactRequest, request: Request):
    if req.website.strip():
        return JSONResponse(content={"ok": True})
    name = req.name.strip()
    email = req.email.strip()
    message = req.message.strip()
    if not name:
        return JSONResponse(status_code=422, content={"error": "Please enter your name or call-sign."})
    if not _EMAIL_RE.match(email):
        return JSONResponse(status_code=422, content={"error": "Please enter a valid return email address."})
    if not message:
        return JSONResponse(status_code=422, content={"error": "Please enter a message before sending."})
    try:
        user = await get_current_user(request)
        uid = user.get("uid", "anonymous")
    except Exception:
        uid = "anonymous"
    msg_id = await asyncio.to_thread(save_contact_message, name, email, req.category, message, uid)
    return JSONResponse(content={"ok": True, "id": msg_id})


@app.get("/history/{case_id}")
@limiter.limit("60/minute")
async def history_get(case_id: str, request: Request):
    try:
        user = await get_current_user(request)
    except Exception as e:
        return getattr(e, "response", JSONResponse(status_code=401, content={"error": "Authentication failed."}))
    if not _valid_case_id(case_id):
        return JSONResponse(status_code=400, content={"error": "Invalid case ID format."})
    case = await asyncio.to_thread(get_case, case_id, user["uid"])
    if not case:
        return JSONResponse(status_code=404, content={"error": f"Case {case_id} not found."})
    return JSONResponse(content=_sanitize_case_response(case))


@app.delete("/history/{case_id}")
@limiter.limit("30/minute")
async def history_delete(case_id: str, request: Request):
    try:
        user = await get_current_user(request)
    except Exception as e:
        return getattr(e, "response", JSONResponse(status_code=401, content={"error": "Authentication failed."}))
    if not _valid_case_id(case_id):
        return JSONResponse(status_code=400, content={"error": "Invalid case ID format."})
    ok = await asyncio.to_thread(delete_case, case_id, user["uid"])
    if not ok:
        return JSONResponse(status_code=404, content={"error": f"Case {case_id} not found."})
    return JSONResponse(content={"deleted": case_id})


# ── re-analyse ────────────────────────────────────────────────────────────────

@app.post("/reanalyze/{case_id}")
@limiter.limit("10/minute")
async def reanalyze(case_id: str, request: Request):
    try:
        user = await get_current_user(request)
    except Exception as e:
        return getattr(e, "response", JSONResponse(status_code=401, content={"error": "Authentication failed."}))
    if not _valid_case_id(case_id):
        return JSONResponse(status_code=400, content={"error": "Invalid case ID format."})
    case = await asyncio.to_thread(get_case, case_id, user["uid"])
    if not case:
        return JSONResponse(status_code=404, content={"error": f"Case {case_id} not found."})
    source_text  = case.get("_source_text", "")
    source_type  = case.get("_source_type", "text")
    source_label = case.get("_source_label", case.get("source_label", ""))
    if not source_text:
        return JSONResponse(status_code=422, content={"error": (
            "This case was saved before re-analysis was supported. "
            "Please run a fresh investigation instead."
        )})
    quota_err = _check_daily_quota(user["uid"])
    if quota_err is not None:
        return quota_err
    try:
        result = await _run_pipeline(
            text             = source_text,
            source_type      = source_type,
            source_label     = source_label,
            user_id          = user["uid"],
            case_id_override = case_id,
            preserve_public  = bool(case.get("is_public", False)),
        )
        return JSONResponse(content=_sanitize_case_response(result))
    except MissingAPIKeyError as e:
        return JSONResponse(status_code=503, content={"error": _safe_error_msg(e)})
    except RateLimitError as e:
        return JSONResponse(status_code=429, content={"error": _safe_error_msg(e)})
    except Exception as e:
        return JSONResponse(status_code=500, content={"error": _safe_error_msg(e)})
