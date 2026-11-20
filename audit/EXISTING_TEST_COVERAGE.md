# Phase Zero — Existing Test Coverage Baseline & Expansion

## Pre-Audit Baseline Suites
- **`test_schema.py`**: `16 passed, 0 failed` (`280.4 ms`). Covered `CaseFile` dataclass serialization, `new_case_id`, `now_iso`, `_str`, `_int`, `_enum`, `_truncate`, `_build` defaults.
- **`test_deployment_readiness.py`**: `33 passed, 0 failed` (`33,629.8 ms`). Covered schema tests, `/`, `/logo1.png`, `/logo2.png`, `/health`, `/history`, `/history/stats`, 404, empty input validation, live `/analyze` -> `/history/{id}` -> `/export/{id}` -> `DELETE`, `.env`/`.gitignore`/`Procfile`.
- **`test_live.py`**: End-to-end live server smoke script (9 tests); lacked auth session headers prior to audit.

## Coverage Gaps Identified & Closed
Pre-audit tests did **not** cover SSRF, BOLA/IDOR (SQLite & Firestore), unauthenticated 401 checks, ZIP/pixel decompression bombs, upload size bounds (>25MB), ReportLab XML injection, frontend XSS guards, prompt injection boundaries, secret scrubbing, or event-loop concurrency. All of these are now permanently tested in `test_comprehensive_audit.py` (`17 passed, 0 failed`).
See [11_FUNCTIONAL_TEST_REPORT.md](./11_FUNCTIONAL_TEST_REPORT.md) and [14_REGRESSION_TEST_REPORT.md](./14_REGRESSION_TEST_REPORT.md) for full post-remediation evidence.
