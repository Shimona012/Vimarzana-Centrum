"""
vimarzana_centrum / api.py
==========================
Full pipeline: ingest → investigate → generate → save → return

Endpoints
---------
GET  /health
POST /analyze          text or URL
POST /analyze/file     any file upload
GET  /history          list past cases
GET  /history/{id}     reopen a specific case
DELETE /history/{id}   delete a case
GET  /history/stats    summary stats
POST /reanalyze/{id}   re-run pipeline on saved case
GET  /export/{id}      download PDF
GET  /export/{id}/debug  PDF debug (returns error as JSON)

Run:
    uvicorn api:app --reload --port 8000
"""

import os, traceback
from pathlib import Path
from contextlib import asynccontextmanager
from fastapi import FastAPI, UploadFile, File, Query, Request
from fastapi.responses import JSONResponse, Response, FileResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from dotenv import load_dotenv
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.util import get_remote_address
from slowapi.errors import RateLimitExceeded

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent

limiter = Limiter(key_func=get_remote_address, default_limits=["200/hour"])

from ingestion import ingest, ingest_youtube, _is_youtube
from case_generator import generate_case_file
from investigation import investigate_claims
from image_fetcher import fetch_exhibit_images
from history import init_db, save_case, list_cases, get_case, delete_case, get_stats
from pdf_export import export_pdf
from multi_source import detect_multi_source, ingest_multi
from groq_client import MissingAPIKeyError, RateLimitError
from auth import get_current_user, _firebase_ready


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    yield


app = FastAPI(title="Vimarzana Centrum", version="13.0.0", lifespan=lifespan)

app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


# ── frontend & static assets ──────────────────────────────────────────────────

@app.get("/")
async def root():
    index_path = BASE_DIR / "index.html"
    if index_path.exists():
        return FileResponse(index_path, media_type="text/html")
    return {"message": "Vimarzana Centrum API is active", "version": "13.0.0"}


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


async def _auth(request: Request):
    try:
        user = await get_current_user(request)
        return user, None
    except Exception as e:
        resp = getattr(e, "response", JSONResponse(status_code=401, content={"error": str(e)}))
        return None, resp

@app.get("/health")
def health():
    tavily_set = bool(os.getenv("TAVILY_API_KEY"))
    groq_set   = bool(os.getenv("GROQ_API_KEY"))
    fb_ready   = _firebase_ready()
    return {
        "status":    "ok",
        "version":   "13.0.0",
        "groq":      "configured" if groq_set   else "MISSING — set GROQ_API_KEY",
        "tavily":    "configured" if tavily_set else "optional — set TAVILY_API_KEY for real evidence",
        "firebase":  "connected"  if fb_ready   else "not configured (using SQLite fallback)",
        "auth_mode": "firebase"   if fb_ready   else "local_bypass",
    }


# ── full pipeline ─────────────────────────────────────────────────────────────

async def _run_pipeline(text: str, source_type: str, source_label: str, user_id: str = "local-user") -> dict:
    """
    Shared pipeline for all /analyze endpoints.

    Steps:
      1. Generate base CaseFile from Groq (claims, structure, AI evidence)
      2. If Tavily key set: fetch real web evidence, merge into case
      3. Fetch real images for exhibits (Wikimedia / Wikipedia)
      4. Save to history
      5. Return final CaseFile dict
    """

    # ── Step 1: base case generation ─────────────────────────────────────────
    case = generate_case_file(
        text         = text,
        source_type  = source_type,
        source_label = source_label,
    )
    case_dict = case.to_dict()

    # store original source text so re-analysis can replay without re-ingestion
    case_dict["_source_text"]  = text[:50000]   # cap at 50k chars
    case_dict["_source_type"]  = source_type
    case_dict["_source_label"] = source_label
    case_dict["_user_id"]      = user_id

    # ── Step 2: real web evidence (Tavily) ────────────────────────────────────
    if os.getenv("TAVILY_API_KEY"):
        invest_result = investigate_claims(
            claims         = case_dict["claims"],
            dominant_topic = case_dict["dominant_topic"],
        )
        if not invest_result["error"] and invest_result["evidence"]:
            # merge real evidence in — real sources take priority, keep AI
            # generated ones that aren't duplicated by URL
            real_urls = {e["source_url"] for e in invest_result["evidence"]}
            ai_only   = [e for e in case_dict["evidence"]
                         if e.get("source_url","#") not in real_urls]
            # real evidence first, then non-duplicate AI evidence, cap at 10
            merged = invest_result["evidence"] + ai_only
            case_dict["evidence"] = merged[:10]
            # re-index IDs
            for i, ev in enumerate(case_dict["evidence"]):
                ev["id"] = f"ev_{i+1:03d}"
            # store search metadata
            case_dict["search_meta"] = invest_result["search_meta"]

    # ── Step 3: real images ───────────────────────────────────────────────────
    if case_dict.get("photos"):
        # collect all named entities from claims for better image queries
        all_entities = []
        for claim in case_dict.get("claims", []):
            all_entities.extend(claim.get("entities", []))
        # deduplicate, keep order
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

    # ── Step 4: save to history ───────────────────────────────────────────────
    save_case(case_dict, user_id)

    return case_dict


# ── endpoints ─────────────────────────────────────────────────────────────────

class TextRequest(BaseModel):
    source: str

@app.post("/analyze")
@limiter.limit("10/minute")
async def analyze_text(req: TextRequest, request: Request):
    try:
        user = await get_current_user(request)
    except Exception as e:
        return getattr(e, "response", JSONResponse(status_code=401, content={"error": str(e)}))
    source = req.source.strip()
    if not source:
        return JSONResponse(status_code=400, content={"error": "Empty input."})
    if detect_multi_source(source):
        ingested = ingest_multi(source)
    elif _is_youtube(source):
        ingested = ingest_youtube(source)
    else:
        ingested = ingest(source)
    if ingested["error"]:
        return JSONResponse(status_code=422, content={"error": ingested["error"]})
    try:
        result = await _run_pipeline(
            text         = ingested["text"],
            source_type  = ingested["source_type"],
            source_label = ingested["source_label"],
            user_id      = user["uid"],
        )
        if ingested.get("sources"):
            result["multi_sources"] = [
                {"label": s.get("source_label",""), "type": s.get("source_type","")}
                for s in ingested["sources"]
            ]
        return JSONResponse(content=result)
    except MissingAPIKeyError as e:
        return JSONResponse(status_code=503, content={"error": str(e)})
    except RateLimitError as e:
        return JSONResponse(status_code=429, content={"error": str(e)})
    except Exception as e:
        return JSONResponse(status_code=500, content={"error": str(e)})


@app.post("/analyze/file")
@limiter.limit("10/minute")
async def analyze_file(request: Request, file: UploadFile = File(...)):
    try:
        user = await get_current_user(request)
    except Exception as e:
        return getattr(e, "response", JSONResponse(status_code=401, content={"error": str(e)}))
    data = await file.read()
    if not data:
        return JSONResponse(status_code=422, content={"error": "Uploaded file is empty."})
    ingested = ingest(data, source_type="file", filename=file.filename)
    if ingested["error"]:
        return JSONResponse(status_code=422, content={"error": ingested["error"]})
    try:
        result = await _run_pipeline(
            text         = ingested["text"],
            source_type  = ingested["source_type"],
            source_label = ingested["source_label"] or file.filename,
            user_id      = user["uid"],
        )
        return JSONResponse(content=result)
    except MissingAPIKeyError as e:
        return JSONResponse(status_code=503, content={"error": str(e)})
    except RateLimitError as e:
        return JSONResponse(status_code=429, content={"error": str(e)})
    except Exception as e:
        return JSONResponse(status_code=500, content={"error": str(e)})


# ── PDF export ────────────────────────────────────────────────────────────────

@app.get("/export/{case_id}/debug")
async def export_case_pdf_debug(case_id: str, request: Request):
    try:
        user = await get_current_user(request)
    except Exception as e:
        return getattr(e, "response", JSONResponse(status_code=401, content={"error": str(e)}))
    case = get_case(case_id, user["uid"])
    if not case:
        return JSONResponse(status_code=404, content={"error": f"Case {case_id} not found."})
    try:
        pdf_bytes = export_pdf(case)
        return JSONResponse(content={"ok": True, "size_bytes": len(pdf_bytes)})
    except Exception as e:
        return JSONResponse(status_code=200, content={
            "ok": False, "error": str(e),
            "traceback": traceback.format_exc(),
        })


@app.get("/export/{case_id}")
async def export_case_pdf(case_id: str, request: Request):
    try:
        user = await get_current_user(request)
    except Exception as e:
        return getattr(e, "response", JSONResponse(status_code=401, content={"error": str(e)}))
    case = get_case(case_id, user["uid"])
    if not case:
        return JSONResponse(status_code=404, content={"error": f"Case {case_id} not found."})
    try:
        pdf_bytes = export_pdf(case)
        filename  = f"vimarzana-{case_id}.pdf"
        return Response(
            content    = pdf_bytes,
            media_type = "application/pdf",
            headers    = {
                "Content-Disposition": f'attachment; filename="{filename}"',
                "Content-Length":      str(len(pdf_bytes)),
            }
        )
    except Exception as e:
        traceback.print_exc()
        return JSONResponse(status_code=500, content={"error": f"PDF export failed: {e}"})


# ── history endpoints ─────────────────────────────────────────────────────────

@app.get("/history")
async def history_list(
    request:  Request,
    limit:    int        = Query(20, ge=1, le=100),
    offset:   int        = Query(0,  ge=0),
    category: str | None = Query(None),
    search:   str | None = Query(None),
):
    try:
        user = await get_current_user(request)
    except Exception as e:
        return getattr(e, "response", JSONResponse(status_code=401, content={"error": str(e)}))
    return JSONResponse(content=list_cases(
        limit=limit, offset=offset,
        category=category, search=search,
        user_id=user["uid"],
    ))


@app.get("/history/stats")
async def history_stats(request: Request):
    try:
        user = await get_current_user(request)
    except Exception as e:
        return getattr(e, "response", JSONResponse(status_code=401, content={"error": str(e)}))
    return JSONResponse(content=get_stats(user["uid"]))


@app.get("/history/{case_id}")
async def history_get(case_id: str, request: Request):
    try:
        user = await get_current_user(request)
    except Exception as e:
        return getattr(e, "response", JSONResponse(status_code=401, content={"error": str(e)}))
    case = get_case(case_id, user["uid"])
    if not case:
        return JSONResponse(status_code=404, content={"error": f"Case {case_id} not found."})
    return JSONResponse(content=case)


@app.delete("/history/{case_id}")
async def history_delete(case_id: str, request: Request):
    try:
        user = await get_current_user(request)
    except Exception as e:
        return getattr(e, "response", JSONResponse(status_code=401, content={"error": str(e)}))
    ok = delete_case(case_id, user["uid"])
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
        return getattr(e, "response", JSONResponse(status_code=401, content={"error": str(e)}))
    case = get_case(case_id, user["uid"])
    if not case:
        return JSONResponse(status_code=404, content={"error": f"Case {case_id} not found."})
    source_text  = case.get("_source_text", "")
    source_type  = case.get("_source_type", "text")
    source_label = case.get("_source_label", case.get("source_label", ""))
    if not source_text:
        return JSONResponse(status_code=422, content={"error":
            "This case was saved before re-analysis was supported. "
            "Please run a fresh investigation instead."})
    try:
        result = await _run_pipeline(
            text         = source_text,
            source_type  = source_type,
            source_label = source_label,
            user_id      = user["uid"],
        )
        result["case_id"] = case_id
        save_case(result, user["uid"])
        return JSONResponse(content=result)
    except MissingAPIKeyError as e:
        return JSONResponse(status_code=503, content={"error": str(e)})
    except RateLimitError as e:
        return JSONResponse(status_code=429, content={"error": str(e)})
    except Exception as e:
        traceback.print_exc()
        return JSONResponse(status_code=500, content={"error": str(e)})
