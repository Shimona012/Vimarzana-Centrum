# 16 — Known Limitations & Residual Risks

---

## 1. Tracked Medium & Low Risks

| ID | Risk / Limitation | Severity | Component | Rationale / Mitigation |
| :--- | :--- | :--- | :--- | :--- |
| **VC-DEP-001** | `requirements.txt` uses unpinned `>=` ranges instead of a deterministic hash/version lockfile (`pip freeze`). | **MEDIUM** | `requirements.txt` | Mitigated temporarily by checking exact versions on host; recommend generating `requirements.lock` on target Embarko Python runtime. |
| **VC-DEP-002** | `PyPDF2==3.0.1` is deprecated/unmaintained (superseded by `pypdf`). | **MEDIUM** | `requirements.txt`, `ingestion.py` | `_pdf()` already prefers `pdfplumber` or `pypdf` when installed; migrate manifest from `PyPDF2` to `pypdf>=5.0.0`. |
| **VC-DEP-003** | `openai-whisper>=20231117` pulls `torch==2.14.0` (~2 GB+), risking Embarko build/memory limits when Groq Whisper already handles cloud audio transcription. | **MEDIUM** | `requirements.txt` | Keep `openai-whisper` optional for local offline builds and omit from cloud `requirements.txt` on Embarko if build image size is constrained. |
| **VC-OPS-001** | Security events (repeated 401s, SSRF blocks, rate-limit trips) log to stdout without structured JSON formatting or alerting integration. | **MEDIUM** | `api.py`, `auth.py` | Secrets are scrubbed (`scrub_secrets`), preventing credential leaks in logs; structured JSON logging recommended post-launch. |
| **VC-OPS-002** | If `REQUIRE_FIREBASE_AUTH` is left `false` on a public Embarko deployment, any browser generating an `X-Local-Session` UUID can consume Groq/Tavily quota (bounded by `10/min`, `200/hr` per IP). | **MEDIUM** | `auth.py`, `api.py` | Operator decision: set `REQUIRE_FIREBASE_AUTH=true` for quota-protected public release, or keep `false` if free anonymous access is intended. |
| **VC-OPS-003** | Privacy Policy modal in `index.html` states "zero data training retention" on Groq/Tavily, which depends on the deployer's external API plan terms. | **MEDIUM** | `index.html` | Operator must verify active Groq & Tavily API data-retention settings or update modal copy to reflect actual provider terms. |
| **VC-UI-001** | Contact Us modal (`handleContactSubmit`) shows a client-side confirmation alert without persisting or emailing the inquiry. | **LOW** | `index.html` | Direct email links (`mailto:`) remain present; wire to a form backend if needed. |
| **VC-ENV-001** | Host lacks `tesseract`, `ffmpeg`, `pdftoppm`, `pdfplumber`, and `pip-audit`; browser E2E (`MediaRecorder`, DOM interactions) not automated in headless CLI. | **LOW (Coverage Gap)** | Local host / CI | `ingestion.py` falls back to Groq Vision for images and provides clear error guidance when `ffmpeg`/`pdf2image` are absent. |

---

## 2. Structural Epistemic & Platform Limitations

- **DNS Rebinding Window**: `validate_safe_url()` validates DNS resolution immediately prior to each `requests.get(..., allow_redirects=False)` hop. For ultra-high-security environments, a custom `HTTPAdapter` pinning the resolved socket IP would prevent theoretical millisecond-window DNS rebinding.
- **In-Memory Rate Limiter**: `slowapi` uses in-memory storage by default; counters reset on restart and are per-worker if multiple `--workers` processes are spawned (`--workers 1` recommended for Embarko unless Redis is attached).
- **LLM Fallback Without Tavily**: If `TAVILY_API_KEY` is omitted or exhausted, `case_generator.py` synthesizes evidence from model knowledge, which can contain inaccurate or broken external URLs despite prompt guardrails. Keeping `TAVILY_API_KEY` active mitigates this.
- **Firestore Full-Owner Stream on `/history` Search**: When searching or sorting without composite Firestore indexes, `_fb_list` streams the calling user's matching documents and sorts in Python. Fast for `<1,000` cases per user; a composite index `(user_id ASC, created_at DESC)` is recommended as per-user history grows.
