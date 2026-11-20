# 14 — Regression Test Report (Post-Final-Edit)

> **Execution Timestamp**: `2026-11-20` (after all code edits to `api.py`, `auth.py`, `history.py`, `ingestion.py`, `multi_source.py`, `groq_client.py`, `case_schema.py`, `case_generator.py`, `investigation.py`, `image_fetcher.py`, `pdf_export.py`, `index.html`, `index_wattback_fx.html`, `test_live.py`).

---

## Automated Suites Executed & Observed Outcomes

| Suite | Command | Total Cases | Passed | Failed | Skipped / Notes |
| :--- | :--- | :---: | :---: | :---: | :--- |
| **Unit & Schema Suite** | `python test_schema.py` | 16 | **16** | **0** | Pure unit tests, deterministic |
| **Pre-Deployment Certification** | `python test_deployment_readiness.py` | 33 | **33** | **0** | Live Groq + Tavily + Wikimedia + Firestore (`INV-2026-8D16`, PDF `264,848 B`) |
| **Security & Audit Regression Suite** | `python test_comprehensive_audit.py` | 17 | **17** | **0** | SSRF, BOLA (SQLite & Firestore), Auth, XSS, ZIP bomb, AI boundary, Secret scrub, Concurrency |
| **Live Uvicorn Integration Suite** | `python test_live.py` (against local `uvicorn api:app --port 8000`) | 9 | **8** | **0** | 1 test (`t_delete`) skipped safely (`<2` pre-existing cases in isolated session); all 8 active assertions passed (`INV-2026-25F0`, `INV-2026-DCF6`, PDF `250,363 B`) |
| **Live Startup & Security Smoke** | `uvicorn api:app --port 8765` | 6 | **6** | **0** | `/`: `200`, `/wattback`: `200`, `/history` unauth: `401`, `/history` session: `200`, SSRF `169.254.169.254`: `422`, empty `/analyze`: `400` |

**Total Automated Checks Executed Post-Final-Edit**: **81** (`80 Passed`, `0 Failed`, `1 Safe Skip`).

---

## Independent Verification Confirmation

- **Windows SQLite File Lock Regression Caught & Resolved**: First run of `test_comprehensive_audit.py` failed 1/17 (`t_sqlite_bola_and_sharing_isolation` threw `WinError 32` on temp directory cleanup because Python `sqlite3.connect` context manager commits without calling `conn.close()`). Fixed `history._connect()` with `@contextmanager` calling `conn.close()` in `finally:`. Re-ran all suites -> **17/17 PASSED**.
- **PDF Bloat Regression Caught & Resolved**: Post-UA fix in `pdf_export.py` initially caused `test_deployment_readiness.py` live PDF export to reach `11,870,105 bytes` due to full-resolution Wikipedia images. Added `pil_img.thumbnail((800, 600))` + `optimize=True`. Re-ran `test_deployment_readiness.py` and `test_live.py` -> PDF dropped to `264,848 B` and `250,363 B` with real images embedded.
- **Unauthenticated History Leak Verified Fixed**: Baseline run returned `200` (`total=9`) on unauthenticated `GET /history`. Post-remediation run against both `TestClient` and live `uvicorn` returned `401 Unauthorized`.
