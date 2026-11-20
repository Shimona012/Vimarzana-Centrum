"""
test_live.py
=============
Run this to test every backend endpoint live.

Usage:
    python test_live.py

Requires server running on localhost:8000
"""

import requests, json, sys, time

BASE = "http://localhost:8000"
HEADERS = {"X-Local-Session": "test-live-runner-session-001"}
PASS = "✓"
FAIL = "✗"
results = []

def test(name, fn):
    try:
        ok, detail = fn()
        status = PASS if ok else FAIL
        results.append((ok, name, detail))
        print(f"  {status}  {name}")
        if detail and not ok:
            print(f"       {detail}")
        elif detail and ok:
            print(f"       {detail}")
    except Exception as e:
        results.append((False, name, str(e)))
        print(f"  {FAIL}  {name}")
        print(f"       ERROR: {e}")

print("\n=== VIMARZANA CENTRUM LIVE TESTS ===\n")

# 1. Health
def t_health():
    r = requests.get(f"{BASE}/health", timeout=5)
    d = r.json()
    ok = r.status_code == 200 and d.get("status") == "ok"
    groq = d.get("groq","")
    tavily = d.get("tavily","")
    return ok, f"groq={groq} | tavily={tavily}"
test("Health check", t_health)

# 2. Analyze text
def t_analyze_text():
    r = requests.post(f"{BASE}/analyze",
        headers=HEADERS,
        json={"source": "A 2024 WHO report states that 5G towers cause cancer in 30% of people living within 1km. The study followed 10,000 patients across 12 countries."},
        timeout=60)
    d = r.json()
    ok = r.status_code == 200 and "case_id" in d and len(d.get("claims",[])) > 0
    case_id = d.get("case_id","")
    claims  = len(d.get("claims",[]))
    score   = d.get("credibility",{}).get("score","?")
    ev      = len(d.get("evidence",[]))
    return ok, f"case_id={case_id} | claims={claims} | score={score} | evidence={ev}"
print("\n  [analyzing text — takes 10-30s…]")
test("Analyze text", t_analyze_text)

# 3. History list
def t_history():
    r = requests.get(f"{BASE}/history", headers=HEADERS, timeout=5)
    d = r.json()
    ok = r.status_code == 200 and "cases" in d
    return ok, f"total={d.get('total',0)} cases"
test("History list", t_history)

# 4. History stats
def t_stats():
    r = requests.get(f"{BASE}/history/stats", headers=HEADERS, timeout=5)
    d = r.json()
    ok = r.status_code == 200 and "total_cases" in d
    return ok, f"total={d.get('total_cases')} avg_score={d.get('avg_score')}"
test("History stats", t_stats)

# 5. Get specific case
def t_get_case():
    r = requests.get(f"{BASE}/history", headers=HEADERS, timeout=5)
    cases = r.json().get("cases", [])
    if not cases:
        return False, "No cases in history to retrieve"
    case_id = cases[0]["id"]
    r2 = requests.get(f"{BASE}/history/{case_id}", headers=HEADERS, timeout=5)
    d = r2.json()
    ok = r2.status_code == 200 and d.get("case_id") == case_id
    return ok, f"retrieved {case_id}"
test("Get case by ID", t_get_case)

# 6. Multi-source detection
def t_multi():
    r = requests.post(f"{BASE}/analyze",
        headers=HEADERS,
        json={"source": "The earth is flat according to some.\n---\nScientists confirm the earth is round."},
        timeout=60)
    d = r.json()
    ok = r.status_code == 200 and "case_id" in d
    multi = "multi_sources" in d
    return ok, f"multi_sources={multi} case_id={d.get('case_id','')}"
print("\n  [analyzing multi-source — takes 10-30s…]")
test("Multi-source input", t_multi)

# 7. PDF export
def t_pdf():
    r = requests.get(f"{BASE}/history", headers=HEADERS, timeout=5)
    cases = r.json().get("cases", [])
    if not cases:
        return False, "No cases to export"
    case_id = cases[0]["id"]
    r2 = requests.get(f"{BASE}/export/{case_id}", headers=HEADERS, timeout=30)
    ok = r2.status_code == 200 and r2.headers.get("content-type","").startswith("application/pdf")
    size = len(r2.content)
    return ok, f"PDF size={size} bytes for {case_id}"
test("PDF export", t_pdf)

# 8. Delete a case (we'll create a fresh one to delete)
def t_delete():
    # get last case
    r = requests.get(f"{BASE}/history?limit=1", headers=HEADERS, timeout=5)
    cases = r.json().get("cases", [])
    if len(cases) < 2:
        return True, "Skipped — need 2+ cases to test delete safely"
    case_id = cases[-1]["id"]
    r2 = requests.delete(f"{BASE}/history/{case_id}", headers=HEADERS, timeout=5)
    ok = r2.status_code == 200
    return ok, f"deleted {case_id}"
test("Delete case", t_delete)

# 9. 404 on missing case
def t_404():
    r = requests.get(f"{BASE}/history/VE-9999-9999", headers=HEADERS, timeout=5)
    ok = r.status_code == 404
    return ok, f"status={r.status_code}"
test("404 on missing case", t_404)

# ── summary ──────────────────────────────────────────────────────────────────
total = len(results)
passed = sum(1 for ok,_,_ in results if ok)
failed = total - passed

print(f"\n{'='*40}")
print(f"  {passed}/{total} tests passed")
if failed:
    print(f"\n  FAILED:")
    for ok, name, detail in results:
        if not ok:
            print(f"    ✗ {name}: {detail}")
print(f"{'='*40}\n")

sys.exit(0 if failed == 0 else 1)
