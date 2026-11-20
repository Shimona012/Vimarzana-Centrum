# 15 — Embarko Deployment Readiness Assessment

> **Target Platform**: Embarko Creator | **Entrypoint (`Procfile`)**: `web: uvicorn api:app --host 0.0.0.0 --port $PORT`

---

## 1. Deployment Configuration Checklist

| Check | Status | Evidence / Configuration Details |
| :--- | :--- | :--- |
| **ASGI Entrypoint & Port Binding** | **PASS** | `Procfile`: `web: uvicorn api:app --host 0.0.0.0 --port $PORT`. Tested live binding & startup readiness on `uvicorn api:app`. |
| **Environment Variable Separation** | **PASS** | `.env` and `firebase_key.json` excluded in `.gitignore`. Runtime uses `os.getenv(...)` cleanly. |
| **Secret Isolation in Git** | **PASS** | Verified zero API keys or private keys tracked in Git (`index.html` hardcoded Firebase key removed; `/config/public` reads optional `FIREBASE_WEB_*` env vars). |
| **Health Check Endpoint** | **PASS** | `GET /health` responds in `~2.5 ms` with HTTP `200`, non-blocking, reporting component configuration status without exposing secret values. |
| **Persistence Assumptions** | **WARN (Verify)** | Cloud Firestore (`FIREBASE_CREDENTIALS_JSON_CONTENT`) is recommended for Embarko because container filesystems (`data/history.db`) are typically ephemeral across restarts/redeploys. `history.py` automatically falls back to SQLite only if Firestore creds are absent. |
| **Auth Policy for Public Internet** | **WARN (Decision)** | Currently defaults to `REQUIRE_FIREBASE_AUTH=false` (allows isolated per-browser Free Local Investigator sessions via `X-Local-Session` UUID alongside Google Sign-In). Set `REQUIRE_FIREBASE_AUTH=true` in Embarko env vars if anonymous public usage should be disabled to protect Groq/Tavily quota! |
| **CORS Origin Restriction** | **ACTION** | Set `ALLOWED_ORIGINS=https://<your-embarko-domain>` in Embarko production environment (defaults to `*` with `allow_credentials=False`). |
| **Docs & Debug Flags** | **ACTION** | Keep `ENABLE_DEBUG_TRACEBACK` unset/false in production. Optionally set `DISABLE_OPENAPI_DOCS=true` to hide `/docs` and `/openapi.json`. |
| **Dependency Footprint (`openai-whisper`)** | **ACTION** | `requirements.txt` includes `openai-whisper>=20231117` (pulls ~2 GB `torch`). If Embarko build container has tight disk/build-time limits, strip `openai-whisper` from cloud `requirements.txt` because Groq `whisper-large-v3` handles audio transcription remotely. |
| **System Binaries (`tesseract`, `ffmpeg`, `poppler`)** | **INFO** | Image OCR works without Tesseract via Groq Vision (`GROQ_API_KEY`). Local `.mp4`/`.mov` video uploads require `ffmpeg` in container image; YouTube URLs work via `yt-dlp` + Groq Whisper without `ffmpeg`. |
| **Rollback Readiness** | **PASS** | Git rollback branch `backup/pre-audit-v13.1` and annotated tag `v13.1-pre-audit` pushed to GitHub (`cd59daaa190c565679569b871456f95d63233283`). |

---

## 2. Recommended Embarko Production Environment Variables

```env
# Required
GROQ_API_KEY=<set in Embarko secret store>

# Recommended for live evidence & persistent multi-device storage
TAVILY_API_KEY=<set in Embarko secret store>
FIREBASE_CREDENTIALS_JSON_CONTENT=<single-line service account JSON in Embarko secret store>

# Public Firebase Web Config (optional; enables Google Sign-In button in UI)
FIREBASE_WEB_API_KEY=<public web API key>
FIREBASE_WEB_AUTH_DOMAIN=investigator-2dcd6.firebaseapp.com
FIREBASE_WEB_PROJECT_ID=investigator-2dcd6
FIREBASE_WEB_STORAGE_BUCKET=investigator-2dcd6.firebasestorage.app
FIREBASE_WEB_MESSAGING_SENDER_ID=792071665
FIREBASE_WEB_APP_ID=<web app id>

# Security Hardening Toggles
ALLOWED_ORIGINS=https://<your-embarko-app-domain>
REQUIRE_FIREBASE_AUTH=true   # or false if Free Local Investigator mode is intentionally public
DISABLE_OPENAPI_DOCS=true
ENABLE_DEBUG_TRACEBACK=false
```
