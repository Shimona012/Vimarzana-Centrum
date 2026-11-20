# 09 — Dependency & Supply-Chain Security (SBOM Report)

> **Environment Audited**: Python `3.14` (`C:\Users\SHIMONA\AppData\Local\Programs\Python\Python314\python.exe`)  
> **Manifest**: `requirements.txt` (`C:\Users\SHIMONA\Desktop\V13.1\requirements.txt`)  
> **Scanner Availability Note**: `pip-audit`, `safety`, and `bandit` are **not installed** in the local environment and could not be executed offline without installing new packages. Exact installed versions and license metadata were extracted directly via `importlib.metadata` and `pip list --format=freeze`.

---

## 1. Software Bill of Materials (Direct Dependencies)

| Package | Manifest Spec | Installed Version | License | Maintenance / Risk Notes |
| :--- | :--- | :--- | :--- | :--- |
| `fastapi` | `>=0.111.0` | `0.141.1` | MIT | Active, modern release. |
| `uvicorn[standard]` | `>=0.29.0` | `0.54.0` | BSD-3-Clause | ASGI server (`h11==0.16.0`, `httptools==0.8.0`, `websockets==15.0.1`). |
| `python-dotenv` | `>=1.0.0` | `1.2.3` | BSD-3-Clause | Active. |
| `requests` | `>=2.31.0` | `2.34.2` | Apache-2.0 | Uses `urllib3==2.7.0`, `certifi==2026.7.22`. |
| `pydantic` | `>=2.0.0` | `2.13.5` | MIT | `pydantic_core==2.46.5`. |
| `python-multipart` | `>=0.0.9` | `0.0.32` | Apache-2.0 | Required for `UploadFile`. |
| `firebase-admin` | `>=6.5.0` | `7.7.0` | Apache-2.0 | Pulls Google Cloud Firestore/Storage/Auth SDKs. |
| `slowapi` | `>=0.1.9` | `0.1.10` | MIT | Pulls `limits==5.8.0`. |
| `httpx` | `>=0.27.0` | `0.28.1` | BSD-3-Clause | Used by Starlette/FastAPI `TestClient`. |
| `beautifulsoup4` | `>=4.12.0` | `4.15.0` | MIT | HTML parser (`soupsieve==2.10`). |
| `pdfplumber` | `>=0.10.0` | **NOT INSTALLED** | MIT (upstream) | Missing in local Python 3.14; `_pdf()` falls back cleanly to `PyPDF2`. |
| `PyPDF2` | `>=3.0.0` | `3.0.1` | BSD-3-Clause | **DEPRECATED / UNMAINTAINED**: PyPDF2 merged back into `pypdf`. Recommend migrating to `pypdf>=5.0.0` (especially given historic PyPDF2 ReDoS/infinite-loop advisories on malformed PDFs). |
| `python-docx` | `>=1.1.0` | `1.2.0` | MIT | Uses `lxml==6.1.3`. Protected by `_validate_zip_archive()`. |
| `openpyxl` | `>=3.1.0` | `3.1.5` | MIT | Read-only mode enabled + `_validate_zip_archive()`. |
| `python-pptx` | `>=0.6.23` | `1.0.2` | MIT | Protected by `_validate_zip_archive()`. |
| `Pillow` | `>=10.0.0` | `12.3.0` | MIT-CMU | `MAX_IMAGE_PIXELS=40_000_000` set against decompression bombs. |
| `pytesseract` | `>=0.3.10` | `0.3.13` | Apache-2.0 | Wrapper only; requires system `tesseract` binary (absent on host). |
| `yt-dlp` | `>=2024.1.0` | `2026.8.19` | Unlicense | Recent build; `max_filesize=25MB` & SSRF guard added. |
| `openai-whisper` | `>=20231117` | `20250625` | MIT | **HEAVY TRANSITIVE FOOTPRINT**: pulls `torch==2.14.0`, `numba`, `llvmlite`, `scipy`, `numpy`. Redundant on cloud deployments where Groq Whisper (`whisper-large-v3`) handles audio! |
| `reportlab` | `>=4.1.0` | `5.0.1` | BSD | All dynamic inputs XML-escaped with `_xml()`. |
| `tavily-python` | `# optional` | `0.8.4` | Check classifiers | Installed locally, though `investigation.py` uses `requests` directly (no import dependency). |

---

## 2. Supply-Chain Findings & Recommendations

| ID | Finding | Severity | Recommendation |
| :--- | :--- | :--- | :--- |
| **VC-DEP-001** | **Unpinned dependency bounds (`>=`) in `requirements.txt`** reduce build reproducibility between local dev and Embarko deployment. | **MEDIUM** | Generate a pinned `requirements.lock` / `pip freeze` for production builds after testing on target Embarko Python runtime. |
| **VC-DEP-002** | **`PyPDF2==3.0.1` is unmaintained/deprecated** in favor of `pypdf`. | **MEDIUM** | Replace `PyPDF2>=3.0.0` with `pypdf>=5.0.0` (`ingestion.py` already checks `_imp("pypdf") or _imp("PyPDF2")`!). |
| **VC-DEP-003** | **`openai-whisper` + `torch==2.14.0` bloat** risks exceeding Embarko container image size/RAM limits (`>2 GB` install footprint) when `GROQ_API_KEY` already executes Whisper in the cloud. | **MEDIUM** | Move `openai-whisper` to an optional `requirements-local-ml.txt` for Embarko cloud deployment while retaining graceful fallback in `ingestion.py`. |
| **VC-DEP-004** | **`pdfplumber` missing locally** (`requirements.txt` lists it, not installed in global Python 3.14). | **LOW** | Verify clean installation in Embarko build image (`pip install -r requirements.txt`). |
| **VC-DEP-005** | **Automated CVE scan not run locally** (`pip-audit`/`safety` absent). | **LOW (Gap)** | Run `pip install pip-audit && pip-audit -r requirements.txt` in CI/CD before Embarko publish. |
