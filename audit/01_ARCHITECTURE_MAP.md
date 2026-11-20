# 01 — Architecture Map (`Vimarzana Centrum`)

> **Audit Scope**: `C:\Users\SHIMONA\Desktop\V13.1` (GitHub remote: `https://github.com/Shimona012/Vimarzana-Centrum.git`)  
> **Baseline Commit**: `cd59daaa190c565679569b871456f95d63233283` (`v13.1-pre-audit` / `backup/pre-audit-v13.1`)  
> **Vault Mirror**: `C:\Users\SHIMONA\Music\Dungeon\Projects\Vimarzana-Centrum`

---

## 1. System Overview & Identity

**Vimarzana Centrum** is a FastAPI + single-page HTML investigative intelligence platform with a detective case-file / corkboard aesthetic. Rather than returning binary True/False labels, it ingests multi-modal inputs (text, URLs, documents, images, audio, video, multi-source comparisons), extracts verifiable atomic claims, optionally retrieves live web evidence via Tavily, evaluates multidimensional credibility, fetches CC-licensed Wikimedia/Wikipedia exhibit imagery, stores dossiers per user (Cloud Firestore with SQLite fallback), and exports formatted forensic PDFs via ReportLab.

---

## 2. Layered Component Architecture

```
+-------------------------------------------------------------------------+
|  PRESENTATION LAYER (Single-Page HTML/CSS/Vanilla JS)                   |
|  - index.html (primary detective workbench, hanging signboard footer)   |
|  - index_wattback_fx.html (experimental FX UI, served at /wattback)     |
|  - Optional Firebase Auth JS SDK (runtime config via /config/public)    |
|  - Per-browser isolated session ID (X-Local-Session)                    |
+------------------------------------+------------------------------------+
                                     | HTTPS / JSON / Multipart FormData
+------------------------------------v------------------------------------+
|  API GATEWAY & SECURITY LAYER (api.py — FastAPI 0.141.1 + Uvicorn)      |
|  - Security Headers Middleware (CSP, X-Frame-Options, nosniff, etc.)    |
|  - CORS Middleware (env-configurable ALLOWED_ORIGINS)                   |
|  - SlowAPI Rate Limiter (200/hr global, 10-60/min per route)            |
|  - Bounded Upload Reader (MAX_FILE_BYTES = 25 MB, Text max 100k chars)  |
|  - Async Worker Offloading (asyncio.to_thread for blocking I/O & CPU)   |
|  - Authentication Gate (auth.py: Firebase ID Token / X-Local-Session)   |
+------+--------------------+-----------------------+---------------------+
       |                    |                       |
       v                    v                       v
+--------------+   +------------------+    +------------------------------+
| LAYER 1:     |   | LAYER 2 & 3:     |    | LAYER 4:                     |
| INGESTION    |   | AI & SEARCH      |    | PERSISTENCE & EXPORT         |
|              |   |                  |    |                              |
| ingestion.py |   | groq_client.py   |    | history.py                   |
| multi_source |   | case_generator.py|    |  - Cloud Firestore (primary) |
|              |   | case_schema.py   |    |  - SQLite data/history.db    |
| SSRF guard,  |   | investigation.py |    |    (fallback)                |
| ZIP bomb     |   | image_fetcher.py |    | pdf_export.py                |
| guard, OCR,  |   |                  |    |  - ReportLab A4 dossier      |
| Whisper,     |   | Prompt boundary  |    |  - Pillow image thumbnailing |
| yt-dlp       |   | tags & secret    |    |  - XML injection escaping    |
|              |   | scrubbing        |    |                              |
+--------------+   +------------------+    +------------------------------+
```

---

## 3. Repository Module Inventory

| File | Role | Key Symbols & Responsibilities |
| :--- | :--- | :--- |
| `api.py` | FastAPI Server & Orchestrator | `app`, `lifespan`, `_run_pipeline_sync`, `_read_bounded_upload`, HTTP middleware & all REST routes |
| `auth.py` | Auth & Session Isolation | `_firebase_ready`, `get_current_user`, `_local_uid_from_session`, `_require_firebase_auth` |
| `case_schema.py` | Data Contract | `CaseFile`, `CredibilityScore`, `Claim`, `EvidenceItem`, `Contradiction`, `PerspectiveGroup`, `StickyNote`, `Photo`, `CorkboardPin`, `FollowUpQuestion`, `new_case_id` |
| `groq_client.py` | LLM Provider Client | `chat`, `chat_json`, `scrub_secrets`, `MissingAPIKeyError`, `RateLimitError`, thread-local `Session` |
| `case_generator.py` | Case Synthesis Engine | `generate_case_file`, `_build`, `_normalize_stance_pcts`, prompt injection boundary & output sanitization |
| `investigation.py` | Live Web Evidence | `investigate_claims` (`ThreadPoolExecutor`), `_search_claim` (Tavily), `_assess_evidence` (Groq), `_balance_stances` |
| `ingestion.py` | Universal Parser | `ingest`, `ingest_youtube`, `validate_safe_url`, `_validate_zip_archive`, `_pdf`, `_docx`, `_xlsx`, `_pptx`, `_epub`, `_image`, `_audio`, `_video_file` |
| `multi_source.py` | Multi-Source Ingestion | `detect_multi_source`, `ingest_multi` (parallel `ThreadPoolExecutor` up to 5 sources) |
| `image_fetcher.py` | Exhibit Image Enrichment | `fetch_exhibit_images` (parallel `ThreadPoolExecutor`), `_fetch_wikipedia_lead_image`, `_fetch_wikimedia` |
| `history.py` | Persistence Layer | `init_db`, `save_case`, `list_cases`, `get_case`, `get_public_case`, `set_case_public`, `delete_case`, `get_stats` |
| `pdf_export.py` | Dossier PDF Generator | `export_pdf`, `_xml`, `_fetch_image` (SSRF-validated + downscaled), vector drawings |
| `index.html` | Primary Frontend UI | Detective desk/corkboard SPA, voice recorder, history drawer, lightbox, hanging footer modals |
| `index_wattback_fx.html` | Experimental FX Frontend | Alternate UI with `/transcribe` review step & WattBack FX styling |
| `Procfile` | Process Entrypoint | `web: uvicorn api:app --host 0.0.0.0 --port $PORT` |
| `requirements.txt` | Dependency Manifest | FastAPI, Uvicorn, Pydantic, SlowAPI, Firebase Admin, document parsers, ReportLab, yt-dlp, Whisper |

---

## 4. Configured AI Models & External Integrations

1. **Groq API (`https://api.groq.com/openai/v1`)** — active provider configured in `.env` and `groq_client.py`:
   - Text reasoning default (`GROQ_MODEL_TEXT` in `.env`): `openai/gpt-oss-120b`
   - Fallback (`GROQ_FALLBACK_MODEL`): `openai/gpt-oss-20b`, secondary fallback: `llama-3.3-70b-versatile`
   - Vision OCR (`GROQ_MODEL_VISION`): `meta-llama/llama-4-scout-17b-16e-instruct`
   - Audio transcription (`GROQ_MODEL_AUDIO`): `whisper-large-v3`
2. **Tavily Search API (`https://api.tavily.com/search`)** — optional live web retrieval (configured in `.env`).
3. **Wikimedia Commons & Wikipedia REST API** — keyless public exhibit image retrieval (`en.wikipedia.org`, `commons.wikimedia.org`).
4. **Google Cloud Vision API (`https://vision.googleapis.com/v1/images:annotate`)** — optional image OCR fallback (`GOOGLE_CLOUD_VISION_KEY` in `.env`, sent via `X-Goog-Api-Key` header).
5. **Wayback Machine (`https://archive.org/wayback/available`) & Google AMP Cache** — paywall/thin-article fallback in `ingestion.py`.
6. **Firebase Admin SDK / Cloud Firestore** — optional cloud persistence & Google ID token authentication (`FIREBASE_CREDENTIALS_JSON_CONTENT` or `FIREBASE_CREDENTIALS_JSON`).
7. **Exa Search**: Mentioned in historical project context; **NOT implemented** in the repository (Tavily is used instead).

---

## 5. Architectural Strengths & Weaknesses Identified During Audit

- **Strengths**: Clean module separation, strict `CaseFile` dataclass contract, dual cloud/local persistence (`history.py`), rich zero-build single-file detective UI.
- **Weaknesses Found & Remediated**:
  1. Unauthenticated access / BOLA flaws in `auth.py` and `history.py` (fixed).
  2. SSRF exposure in URL scraping, YouTube ingestion, and PDF image downloading (fixed).
  3. Synchronous blocking calls in async FastAPI handlers & sequential search/image HTTP requests (fixed with `asyncio.to_thread` + `ThreadPoolExecutor`).
  4. ReportLab XML injection & 11.8 MB unscaled PDF image bloat (fixed with `_xml()` + `thumbnail((800, 600))`).
  5. Hardcoded Firebase Web API key in `index.html` and missing `safeUrl()`/`safeColor()` XSS guards (fixed).
  6. Unbounded prompt/input boundaries and lack of secret scrubbing on upstream errors (fixed).
