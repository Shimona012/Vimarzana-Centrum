# 03 — API & Integration Inventory

> **Framework**: FastAPI `0.141.1` (`api.py`) | **Global Default Rate Limit**: `200/hour` per IP (`slowapi`)

---

## 1. HTTP Endpoint Inventory

| Method | Path | Auth Required | Rate Limit | Request / Params | Response | Handler / Notes |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `GET` | `/` | No (Public UI) | `200/hr` | None | `text/html` (`index.html`) | Serves primary SPA; fallback JSON if missing. |
| `GET` | `/wattback` | No (Public UI) | `200/hr` | None | `text/html` (`index_wattback_fx.html`) | Experimental FX UI; 404 JSON if missing. |
| `GET` | `/logo1.png`, `/LOGO1.PNG`, `/favicon.ico` | No | `200/hr` | None | `image/png` | Brand icon asset. |
| `GET` | `/logo2.png`, `/LOGO2.PNG` | No | `200/hr` | None | `image/png` | Secondary brand icon asset. |
| `GET` | `/config/public` | No | `60/min` | None | JSON `{configured, firebase}` | Returns non-secret `FIREBASE_WEB_*` vars only if configured; never server secrets. |
| `GET` | `/health` | No | `200/hr` | None | JSON status | Reports `groq`, `tavily`, `firebase` boolean status & `auth_mode`. Never prints keys. |
| `POST` | `/analyze` | **Yes** (`get_current_user`) | `10/min` | JSON `{"source": str (<=100k chars)}` | JSON `CaseFile` | Ingests text/URL/YouTube/multi-source -> pipeline -> saves -> returns sanitized CaseFile. |
| `POST` | `/analyze/file` | **Yes** (`get_current_user`) | `10/min` | Multipart `file` (`<=25 MB`) | JSON `CaseFile` | Bounded chunked read (413 if >25MB) -> `ingest` -> pipeline -> sanitized CaseFile. |
| `POST` | `/transcribe` | **Yes** (`get_current_user`) | `20/min` | Multipart `file` (`<=25 MB`) | JSON `{text, source_label, source_type}` | Transcribes audio/video for user review prior to analysis. |
| `GET` | `/history` | **Yes** (`get_current_user`) | `60/min` | Query: `limit(1..100)`, `offset(>=0)`, `category`, `search` | JSON `{cases, total, limit, offset}` | Strictly scoped to `user["uid"]`. |
| `GET` | `/history/stats` | **Yes** (`get_current_user`) | `60/min` | None | JSON `{total_cases, avg_score, categories}` | Strictly scoped to `user["uid"]`. |
| `GET` | `/history/{case_id}` | **Yes** (`get_current_user`) | `60/min` | Path `case_id` (`[A-Za-z0-9_-]{3,64}`) | JSON `CaseFile` | Ownership enforced (`404` if not owned). Strips `_user_id` & `_source_text`. |
| `DELETE` | `/history/{case_id}` | **Yes** (`get_current_user`) | `30/min` | Path `case_id` | JSON `{deleted: case_id}` | Ownership enforced in both Firestore and SQLite (`404` otherwise). |
| `POST` | `/history/{case_id}/share` | **Yes** (`get_current_user`) | `30/min` | JSON `{"is_public": bool}` | JSON `{case_id, is_public, share_path}` | Sets `is_public` flag only if caller owns `case_id`. |
| `GET` | `/share/{case_id}` | No (if `is_public=True`) | `60/min` | Path `case_id` | JSON `CaseFile` | Returns case ONLY if `is_public == True`; strips `_user_id` & `_source_text`. |
| `POST` | `/reanalyze/{case_id}` | **Yes** (`get_current_user`) | `10/min` | Path `case_id` | JSON `CaseFile` | Re-runs pipeline using stored `_source_text` without creating duplicate IDs. |
| `GET` | `/export/{case_id}` | **Yes** (`get_current_user`) | `30/min` | Path `case_id` | `application/pdf` attachment | Ownership enforced; generates ReportLab PDF dossier. |
| `GET` | `/export/{case_id}/debug` | **Yes** (`get_current_user`) | `10/min` | Path `case_id` | JSON `{ok, size_bytes}` | Ownership enforced; stack trace suppressed unless `ENABLE_DEBUG_TRACEBACK=true`. |
| `GET` | `/docs`, `/redoc`, `/openapi.json` | Configurable | FastAPI default | None | Swagger/OpenAPI | Can be disabled in production via `DISABLE_OPENAPI_DOCS=true`. |

---

## 2. Outbound External Service Integrations

| Service | Module | Endpoint / Protocol | Auth Mechanism | Data Transmitted Outbound |
| :--- | :--- | :--- | :--- | :--- |
| **Groq Chat Completions** | `groq_client.py` | `POST https://api.groq.com/openai/v1/chat/completions` | `Authorization: Bearer GROQ_API_KEY` | System prompt, truncated source text (`<=6000` words), or Tavily snippets (`<=300` chars each). |
| **Groq Vision OCR** | `ingestion.py` | `POST https://api.groq.com/openai/v1/chat/completions` | `Authorization: Bearer GROQ_API_KEY` | Base64 JPEG image bytes + OCR instruction. |
| **Groq Whisper** | `ingestion.py` | `POST https://api.groq.com/openai/v1/audio/transcriptions` | `Authorization: Bearer GROQ_API_KEY` | Raw audio file bytes (`<=24 MB`). |
| **Tavily Search** | `investigation.py` | `POST https://api.tavily.com/search` | JSON `api_key: TAVILY_API_KEY` | Extracted claim text (`<=200` chars). |
| **Google Cloud Vision** | `ingestion.py` | `POST https://vision.googleapis.com/v1/images:annotate` | Header `X-Goog-Api-Key` | Base64 image bytes (only if Tesseract + Groq Vision fail). |
| **Wikimedia / Wikipedia** | `image_fetcher.py` | `GET https://en.wikipedia.org/...` & `https://commons.wikimedia.org/w/api.php` | Public `User-Agent` | Short 2–4 word topic/entity queries. |
| **User-Supplied Web URLs** | `ingestion.py`, `pdf_export.py` | `GET` (SSRF-validated public HTTP/HTTPS) | None | Target URL fetch (`<=5 MB` web page, `<=8 MB` PDF image). |
| **Wayback / AMP Cache** | `ingestion.py` | `GET https://archive.org/wayback/available`, `*.cdn.ampproject.org` | None | Target public URL when direct scrape returns `<400` chars. |
| **Firebase Auth & Firestore** | `auth.py`, `history.py` | `firebase-admin` gRPC/HTTPS | Service Account JSON | ID tokens (verification), serialized CaseFile documents (`vimarzana_cases`). |
