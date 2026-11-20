# 06 — OWASP ASVS 5.0.0 Verification Matrix (Tailored Level 2)

> **Target Standard**: OWASP Application Security Verification Standard (ASVS) 5.0.0 — Level 2 (tailored to Vimarzana Centrum's architecture: stateless FastAPI + Firebase Auth/Local Session + single-page HTML + external LLM/Search APIs).  
> **Exclusions Rationale**: Password/credential storage & MFA checks (V2 password lifecycle) are delegated to Firebase Authentication (Google Sign-In OAuth); SQL database storage checks apply only to SQLite fallback (`data/history.db`), as Cloud Firestore is schema-less via Admin SDK.

| ASVS Area | Control ID | Requirement (Tailored to Scope) | Status | Verification Evidence |
| :--- | :--- | :--- | :--- | :--- |
| **V1 Architecture** | V1.2.1 | Strict separation of untrusted user/web input, backend mediation, secret store, and external AI calls. | **PASS** | `api.py` mediates all model/DB/search calls; `groq_client.py` injects keys server-side only (`04_DATA_FLOW_AND_TRUST_BOUNDARIES.md`). |
| **V1 Architecture** | V1.4.1 | Trusted server-side authorization and schema enforcement on all data boundaries. | **PASS** | `case_generator.py:_build` and `history.py` enforce all constraints server-side. |
| **V2 Authentication** | V2.1.1 / V2.1.5 | Enforce strong authentication verification via Firebase Admin `verify_id_token` without silent downgrade. | **PASS** | `auth.py` rejects invalid/forged Bearer tokens with `401` (`t_auth_enforces_401_and_session_isolation`). |
| **V2 Authentication** | V2.8.1 | Support strict production auth mode disabling anonymous/local mode (`REQUIRE_FIREBASE_AUTH`). | **PASS** | Verified in `auth.py` and `test_comprehensive_audit.py`. |
| **V3 Session Mgmt** | V3.2.1 | Local investigator sessions must use high-entropy non-spoofable per-browser tokens, never raw display names. | **PASS** | `index.html` / `index_wattback_fx.html` generate `crypto.randomUUID()` -> `X-Local-Session` -> SHA-256 `uid` in `auth.py`. |
| **V4 Access Control** | V4.1.1 | Deny access by default to protected resources when unauthenticated (`fb_ready=True`). | **PASS** | `GET /history` unauthenticated returns `401` (verified via TestClient & live Uvicorn). |
| **V4 Access Control** | V4.2.1 | Prevent BOLA/IDOR across `/history`, `/export`, `/reanalyze`, `/share` in both SQLite and Firestore. | **PASS** | Fixed `_fb_delete`, `_sq_get`, `_sq_list`, `_sq_delete`; verified in `t_sqlite_bola_and_sharing_isolation` and `t_firestore_bola_delete_protection`. |
| **V5 Input Validation** | V5.1.1 | Validate `case_id` path format, text payload length (`<=100k`), and multipart upload size (`<=25MB`). | **PASS** | `_CASE_ID_RE`, `Field(max_length=100_000)`, `_read_bounded_upload` (`413` verified). |
| **V5 Input Validation** | V5.2.1 | Neutralize HTML/JS/XML injection in rendered UI and generated PDFs. | **PASS** | `esc()`, `safeUrl()`, `safeColor()` in HTML; `_xml()` in `pdf_export.py` verified via `t_pdf_xml_injection_and_ssrf_guard`. |
| **V5 Input Validation** | V5.2.6 | Protect against SSRF in all server-side URL fetchers and redirect chains. | **PASS** | `validate_safe_url()` blocks private/loopback/metadata IPs & redirects in `ingestion.py` and `pdf_export.py`. |
| **V5 Input Validation** | V5.2.8 | Defend against decompression/ZIP bombs and pixel-flood images. | **PASS** | `_validate_zip_archive()` (<=1000 entries, <=50MB) and `PIL.Image.MAX_IMAGE_PIXELS=40_000_000` verified. |
| **V7 Error & Logging** | V7.1.1 / V7.4.1 | Do not expose secrets, keys, or unrequested stack traces in HTTP error responses. | **PASS** | `scrub_secrets()` + `_safe_error_msg()` in `api.py`; `/debug` traceback gated behind `ENABLE_DEBUG_TRACEBACK`. |
| **V7 Error & Logging** | V7.2.1 | Structured, centralized security event logging & alerting for auth/SSRF anomalies. | **NOT PASSED (Medium)** | Currently logs to stdout via `print`/`logging`; structured audit logging noted in `16_KNOWN_LIMITATIONS_AND_RISKS.md`. |
| **V8 Data Protection** | V8.2.1 / V8.3.4 | Strip internal metadata (`_user_id`, `_source_text`) from client/public share payloads and remove keys from Git. | **PASS** | `_sanitize_case_response()` and `get_public_case()` strip internal fields; Firebase key removed from `index.html`. |
| **V10 Malicious Code** | V10.3.2 | Ensure third-party dependency manifest is inventoried and free of known critical integrity gaps. | **PARTIAL** | Full SBOM generated (`09_DEPENDENCY_AND_SBOM_REPORT.md`); `pip-audit` scanner unavailable offline, unpinned `>=` ranges noted. |
| **V12 File Handling** | V12.1.1 / V12.3.1 | Process uploads in memory or safe `tempfile` with strict cleanup and extension sanitization. | **PASS** | `_safe_ext()` + `try...finally: os.unlink()` in `ingestion.py`. |
| **V13 API & Web** | V13.1.3 / V14.4.1 | Enforce CORS least privilege, rate limiting, and defensive HTTP security headers. | **PASS** | Verified `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, `Permissions-Policy`, `CSP`, and `SlowAPI` limits. |
| **V14 Configuration** | V14.1.1 | Verify clean `.gitignore`, environment separation, and non-root/safe container/Procfile configuration. | **PASS** | `.env`, `firebase_key.json`, `*.db` excluded from Git; `DISABLE_OPENAPI_DOCS` flag supported. |

### ASVS Summary Metrics
- **Applicable Controls Assessed**: 18
- **Passed**: 16
- **Partial / Tracked**: 1 (`V10.3.2` — offline CVE scanner & pinned lockfile)
- **Failed (Medium / Non-Blocker)**: 1 (`V7.2.1` — structured JSON security logging)
- **Not Tested**: 0
