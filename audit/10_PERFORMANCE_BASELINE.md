# 10 — Performance Baseline & Optimization Report

> **Test Host**: Windows (Python 3.14, `TestClient` + live `uvicorn` worker)  
> **Methodology**: Measured baseline before edits, identified bottlenecks, applied optimizations, and re-measured.

---

## 1. Before vs. After Benchmark Comparison

| Metric | Baseline (Pre-Audit) | Post-Remediation | Delta / Observation |
| :--- | :--- | :--- | :--- |
| **Cold App Import (`import api`)** | `1078.6 ms` | `969.4 ms` | `-10.1%` (includes Firebase Admin init) |
| **`GET /` (`index.html`)** | `21.8 ms` (`161,744 B`) | `22.3 ms` (`165,390 B`) | Fast static `FileResponse` |
| **`GET /health`** | `2.6 ms` | `2.5 ms` | Non-blocking |
| **`GET /history` (authorized)** | `540.4 ms` | `342.2 ms` | `-36.7%` (uses `FieldFilter` without warning) |
| **`GET /history/stats` (authorized)** | `186.1 ms` | `54.4 ms` | `-70.8%` |
| **`export_pdf()` (no remote images)** | `15.5 ms` (`6,807 B`) | `18.2 ms` (`7,115 B`) | Added XML escaping & vector dots |
| **`GET /export/{id}` (live w/ exhibit photos)** | `14,736 B` (images failed silently w/o UA) -> `11,870,105 B` (full-res Wikipedia originals) | **`264,848 B`** (`258 KB`, live Apollo 11 case `INV-2026-8D16`; `250,363 B` in `test_live.py`) | **-97.8% PDF size reduction** via `pil_img.thumbnail((800, 600))` + `optimize=True` |
| **Process RSS (Idle + FastAPI + Firebase)** | `109.0 MB` | `109.5 MB` | Well within standard 512 MB cloud worker limits |
| **Concurrent Request Event-Loop Blocking** | All routes ran synchronous I/O (`requests`, `pdf_export`, `firestore`, `sqlite`) directly inside `async def` handlers, freezing `/health` and other clients. | Offloaded via `await asyncio.to_thread(...)`; verified `0.35s` simulated slow ingestion allowed parallel `/health` checks to complete without blocking. | Event loop stays unblocked (`t_concurrent_non_blocking_requests` PASS). |

---

## 2. Concurrency & Network Optimizations Applied

1. **Event-Loop Offloading (`api.py`)**: All blocking endpoints (`/analyze`, `/analyze/file`, `/transcribe`, `/reanalyze/{id}`, `/export/{id}`, `/history*`, `/share/{id}`) now run synchronous parsers, HTTP requests, ReportLab rendering, and Firestore/SQLite I/O inside `asyncio.to_thread`.
2. **Parallel External Fan-Out**:
   - `investigation.py`: Searches & assesses up to 4 top claims concurrently via `ThreadPoolExecutor(max_workers=4)`.
   - `image_fetcher.py`: Fetches up to 4 exhibit images concurrently via `ThreadPoolExecutor(max_workers=4)`.
   - `multi_source.py`: Ingests up to 5 multi-source URLs concurrently via `ThreadPoolExecutor(max_workers=5)`.
3. **Thread-Safe HTTP Connection Pooling (`groq_client.py`)**: Per-thread `requests.Session()` avoids repeated TLS handshakes across concurrent claim assessments.
4. **Streaming & Memory Bounds**:
   - `_read_bounded_upload()` in `api.py` reads uploads in 1 MB chunks and aborts immediately with `413` above `25 MB` instead of buffering unbounded files in memory.
   - `_fetch_url()` caps web page downloads at `5 MB`; `_fetch_image()` caps exhibit image downloads at `8 MB`; `openpyxl` opens spreadsheets with `read_only=True` and explicitly calls `wb.close()`.
   - `history._connect()` deterministically closes SQLite connections via `contextlib.contextmanager`.

---

## 3. Recommended Embarko Resource Budgets

- **RAM Budget**: `512 MB – 1 GB` (idle ~`110 MB`; headroom for simultaneous PDF rendering and image thumbnailing — provided `openai-whisper`/`torch` is excluded from cloud build; see `09_DEPENDENCY_AND_SBOM_REPORT.md`).
- **Request Timeout**: Configure gateway/Uvicorn keep-alive & upstream request timeouts `>= 60s` (`_run_pipeline` typically takes `8s–30s` end-to-end when Groq + Tavily + Wikimedia all execute live).
- **Concurrency**: `1–2` Uvicorn workers (`--workers 1` with `asyncio.to_thread` shares `slowapi` in-memory rate-limit counters cleanly across requests).
