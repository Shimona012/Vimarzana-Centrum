# 11 — Functional Test Report & Coverage Matrix

> **Test Suites Executed**:
> 1. `test_schema.py` — 16 unit/schema tests (**16/16 PASSED**)
> 2. `test_deployment_readiness.py` — 33 pre-deployment certification tests (**33/33 PASSED**)
> 3. `test_comprehensive_audit.py` — 17 security, edge-case, AI-isolation, & concurrency tests (**17/17 PASSED**)
> 4. `test_live.py` — 9 live `uvicorn` end-to-end API tests (**8 executed & PASSED, 1 safely skipped when `<2` cases present**)

---

## Feature-by-Feature Verification Matrix

| Test ID | Feature / Scenario | Suite / Source | Expected Outcome | Observed Result | Status |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **FT-01** | Schema construction, `to_dict`, non-mutating `from_dict` | `test_schema.py`, `test_comprehensive_audit.py` | Valid `CaseFile` roundtrip, unknown keys ignored, input unchanged | 16/16 + audit schema check passed | **PASS** |
| **FT-02** | Credibility & stance % normalization (`(90,90,90)`, `(0,0,0)`) | `test_comprehensive_audit.py` | `supporting_pct + opposing_pct + neutral_pct == 100` | Summed to `100` cleanly | **PASS** |
| **FT-03** | Static UI serving (`/`, `/wattback`, `/logo1.png`, `/logo2.png`) | `test_deployment_readiness.py`, Live smoke | HTTP 200 HTML/PNG responses | `/`: 200 (164,772 B), `/wattback`: 200 (124,488 B) | **PASS** |
| **FT-04** | Health & runtime public config (`/health`, `/config/public`) | `test_deployment_readiness.py`, Live smoke | `status=ok`, zero secrets exposed | `groq=configured`, `tavily=configured`, `auth=firebase` | **PASS** |
| **FT-05** | Live text investigation (`POST /analyze` -> Groq + Tavily + Wikimedia + Firestore) | `test_deployment_readiness.py`, `test_live.py` | Valid CaseFile saved & scored accurately | Apollo 11 scored `92`; 5G cancer scored `30` (10 evidence items) | **PASS** |
| **FT-06** | Multi-source ingestion (`---` separator) | `test_live.py` | `multi_sources` returned & analyzed together | `multi_sources=True` (`INV-2026-DCF6`) | **PASS** |
| **FT-07** | Empty input & empty file validation | `test_deployment_readiness.py` | HTTP 400 on whitespace text, 422 on 0-byte upload | `400` and `422` returned cleanly | **PASS** |
| **FT-08** | Oversized text (>100k chars) & oversized upload (>25MB) | `test_comprehensive_audit.py` | HTTP 422 on text, HTTP 413 on `/analyze/file` & `/transcribe` | `422` and `413` returned cleanly | **PASS** |
| **FT-09** | Malformed/corrupted PDF & unknown binary file | `test_comprehensive_audit.py` | Graceful 422 / error dict without unhandled crash | Rejected with clear error message | **PASS** |
| **FT-10** | Case History CRUD (`GET /history`, `/history/stats`, `/history/{id}`, `DELETE`) | `test_deployment_readiness.py`, `test_live.py` | Create -> Retrieve -> Delete -> 404 verified | All assertions passed live on Firestore | **PASS** |
| **FT-11** | Public shareable case link (`POST /history/{id}/share`, `GET /share/{id}`) | `test_comprehensive_audit.py` | Public link works when `is_public=True`, 404 when revoked, private fields stripped | Verified in isolated SQLite test | **PASS** |
| **FT-12** | PDF dossier export (`/export/{id}`, `/export/{id}/debug`) | `test_deployment_readiness.py`, `test_live.py` | Valid `%PDF-` binary with exhibit photos & vector charts | `264,848 B` (`INV-2026-8D16`), `250,363 B` (`INV-2026-25F0`) | **PASS** |
| **FT-13** | Groq 429 rate-limit fallback & Tavily network timeout | `test_comprehensive_audit.py` | Retries `MODEL_FALLBACK`; Tavily timeout degrades cleanly | Passed via deterministic mocks | **PASS** |
| **FT-14** | Non-blocking async concurrency under slow ingestion | `test_comprehensive_audit.py` | `/health` responds immediately during slow `/analyze` | Completed `<0.35s` in parallel | **PASS** |
| **FT-15** | Live browser UI / Voice Recorder / YouTube download / Tesseract & ffmpeg | N/A | Interactive browser DOM, mic recording, external media binaries | Not automated in headless environment; `tesseract`/`ffmpeg`/`pdftoppm` absent locally | **NOT TESTED (Local Gap)** |
