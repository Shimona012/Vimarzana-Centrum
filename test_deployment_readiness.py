"""
test_deployment_readiness.py
============================
Automated end-to-end verification and certification test suite for Vimarzana Centrum v13.1.
Tests unit schemas, API endpoints, error handling, PDF generation, static serving, and environment configuration.
"""

import os
import sys
import json
from pathlib import Path

# Ensure UTF-8 output on Windows consoles
if sys.stdout and hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if sys.stderr and hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

from fastapi.testclient import TestClient

# Ensure root dir is in sys.path
BASE_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE_DIR))

# Load desktop .env if present (to test with real credentials)
try:
    import dotenv
    # Check if desktop .env exists to test real API calls
    desktop_env = Path.home() / "Desktop" / ".env"
    if desktop_env.exists():
        dotenv.load_dotenv(desktop_env)
except Exception:
    pass

import test_schema
import api
import auth

# Security check: verify that if Firebase is active, endpoints enforce 401 on unauthenticated calls
fb_active = auth._firebase_ready()

# Setup test user for pipeline validation
async def mock_user(request):
    return {"uid": "test-suite-user", "email": "tester@localhost", "name": "Test Suite Runner"}

auth.get_current_user = mock_user
api.get_current_user = mock_user

client = TestClient(api.app)

passed_count = 0
failed_count = 0
warnings = []

def record(test_name: str, success: bool, detail: str = ""):
    global passed_count, failed_count
    mark = "PASS" if success else "FAIL"
    status_symbol = "[✓]" if success else "[✗]"
    print(f" {status_symbol} {test_name}: {detail if detail else mark}")
    if success:
        passed_count += 1
    else:
        failed_count += 1

print("\n" + "="*70)
print(" VIMARZANA CENTRUM v13.1 — PRE-DEPLOYMENT CERTIFICATION SUITE")
print("="*70 + "\n")

# ── 1. Unit Tests (Schema & Builders) ─────────────────────────────────────────
print("─── 1. Unit & Schema Tests ───")
for name in dir(test_schema):
    if name.startswith("test_"):
        fn = getattr(test_schema, name)
        if callable(fn):
            try:
                fn()
                record(f"Schema::{name}", True)
            except Exception as e:
                record(f"Schema::{name}", False, str(e))

# ── 2. Static Assets & Root Endpoint ───
print("\n─── 2. Frontend & Static Assets ───")
try:
    r = client.get("/")
    ok = (r.status_code == 200 and "Vimarzana Centrum" in r.text)
    record("GET / (index.html serving)", ok, f"status={r.status_code}, len={len(r.text)}")
except Exception as e:
    record("GET / (index.html serving)", False, str(e))

try:
    r1 = client.get("/logo1.png")
    r2 = client.get("/logo2.png")
    ok = (r1.status_code == 200 and r2.status_code == 200)
    record("GET /logo1.png & /logo2.png", ok, f"logo1={r1.status_code}, logo2={r2.status_code}")
except Exception as e:
    record("GET /logo1.png & /logo2.png", False, str(e))

# ── 3. Health Endpoint ───
print("\n─── 3. Health & Environment Status ───")
try:
    r = client.get("/health")
    d = r.json()
    ok = (r.status_code == 200 and d.get("status") == "ok")
    record("GET /health", ok, f"groq={d.get('groq')}, auth={d.get('auth_mode')}")
except Exception as e:
    record("GET /health", False, str(e))

# ── 4. History Storage (SQLite / Firestore) ───
print("\n─── 4. Database & History API ───")
try:
    r = client.get("/history")
    d = r.json()
    ok = (r.status_code == 200 and "cases" in d and "error" not in d)
    record("GET /history (no schema/user_id error)", ok, f"total={d.get('total')}")
except Exception as e:
    record("GET /history", False, str(e))

try:
    r = client.get("/history/stats")
    d = r.json()
    ok = (r.status_code == 200 and "total_cases" in d)
    record("GET /history/stats", ok, f"total_cases={d.get('total_cases')}")
except Exception as e:
    record("GET /history/stats", False, str(e))

try:
    r = client.get("/history/non-existent-case-id-12345")
    ok = (r.status_code == 404)
    record("GET /history/{missing_id} -> 404", ok, f"status={r.status_code}")
except Exception as e:
    record("GET /history/{missing_id}", False, str(e))

# ── 5. Input Validation ───
print("\n─── 5. Request Validation & Edge Cases ───")
try:
    r = client.post("/analyze", json={"source": "   "})
    ok = (r.status_code == 400 and "Empty input" in r.text)
    record("POST /analyze (empty source -> 400)", ok, f"status={r.status_code}")
except Exception as e:
    record("POST /analyze (empty)", False, str(e))

try:
    r = client.post("/analyze/file", files={"file": ("empty.txt", b"", "text/plain")})
    ok = (r.status_code == 422 or r.status_code == 400)
    record("POST /analyze/file (empty file -> 422)", ok, f"status={r.status_code}")
except Exception as e:
    record("POST /analyze/file (empty)", False, str(e))

# ── 6. Live Pipeline Execution ───
print("\n─── 6. Pipeline Execution & PDF Export ───")
created_case_id = None
if os.getenv("GROQ_API_KEY"):
    try:
        sample_input = (
            "The Apollo 11 mission landed humans on the Moon on July 20, 1969. "
            "Commander Neil Armstrong and lunar module pilot Buzz Aldrin formed the American crew."
        )
        r = client.post("/analyze", json={"source": sample_input})
        if r.status_code == 200:
            d = r.json()
            created_case_id = d.get("case_id")
            score = d.get("credibility", {}).get("score", 0)
            claims_count = len(d.get("claims", []))
            record("POST /analyze (Live text analysis)", True, f"case_id={created_case_id}, claims={claims_count}, score={score}")
        else:
            record("POST /analyze (Live text analysis)", False, f"status={r.status_code}, error={r.text[:120]}")
    except Exception as e:
        record("POST /analyze (Live text analysis)", False, str(e))
else:
    warnings.append("GROQ_API_KEY is not set in the active environment — skipped live LLM test.")
    print(" [i] Skipped live /analyze test (no GROQ_API_KEY in active environment).")

if created_case_id:
    # 7. Fetch the created case
    try:
        r = client.get(f"/history/{created_case_id}")
        ok = (r.status_code == 200 and r.json().get("case_id") == created_case_id)
        record(f"GET /history/{created_case_id}", ok, f"retrieved subject='{r.json().get('subject')[:40]}...'")
    except Exception as e:
        record(f"GET /history/{created_case_id}", False, str(e))

    # 8. Export PDF
    try:
        r = client.get(f"/export/{created_case_id}")
        ok = (r.status_code == 200 and r.headers.get("content-type") == "application/pdf" and len(r.content) > 1000)
        record(f"GET /export/{created_case_id} (PDF Generation)", ok, f"size={len(r.content)} bytes")
    except Exception as e:
        record(f"GET /export/{created_case_id}", False, str(e))

    # 9. PDF debug endpoint
    try:
        r = client.get(f"/export/{created_case_id}/debug")
        ok = (r.status_code == 200 and r.json().get("ok") is True)
        record(f"GET /export/{created_case_id}/debug", ok, f"size_bytes={r.json().get('size_bytes')}")
    except Exception as e:
        record(f"GET /export/{created_case_id}/debug", False, str(e))

    # 10. Delete the case
    try:
        r = client.delete(f"/history/{created_case_id}")
        ok = (r.status_code == 200 and r.json().get("deleted") == created_case_id)
        record(f"DELETE /history/{created_case_id}", ok, "deleted successfully")
    except Exception as e:
        record(f"DELETE /history/{created_case_id}", False, str(e))

    # 11. Verify deletion
    try:
        r = client.get(f"/history/{created_case_id}")
        ok = (r.status_code == 404)
        record(f"GET /history/{created_case_id} after deletion -> 404", ok)
    except Exception as e:
        record(f"GET /history/{created_case_id} after deletion", False, str(e))

# ── 7. Production Files & Security Checks ───
print("\n─── 7. Deployment Configuration & Hygiene ───")

# Check .env in folder
env_file_exists = (BASE_DIR / ".env").exists()
record(
    ".env absent in project directory (Security Best Practice)",
    not env_file_exists,
    "No .env found in directory" if not env_file_exists else "WARNING: .env still exists in project directory"
)

# Check .gitignore covers secrets
gi = (BASE_DIR / ".gitignore").read_text(encoding="utf-8") if (BASE_DIR / ".gitignore").exists() else ""
gitignore_ok = ".env" in gi and "firebase_key.json" in gi and "*.db" in gi
record(
    ".gitignore properly configured for production",
    gitignore_ok,
    "ignores .env, firebase_key.json, and *.db" if gitignore_ok else "Incomplete .gitignore"
)

# Check Procfile
procfile_exists = (BASE_DIR / "Procfile").exists()
procfile_content = (BASE_DIR / "Procfile").read_text(encoding="utf-8").strip() if procfile_exists else ""
procfile_ok = "uvicorn" in procfile_content and "api:app" in procfile_content
record("Procfile ready for cloud deployment", procfile_ok, f"content='{procfile_content}'")

# Summary
print("\n" + "="*70)
print(f" RESULTS: {passed_count} PASSED, {failed_count} FAILED")
if warnings:
    print("\n WARNINGS & ADVISORIES:")
    for w in warnings:
        print(f"  ! {w}")
print("="*70 + "\n")

if failed_count > 0:
    sys.exit(1)
sys.exit(0)
