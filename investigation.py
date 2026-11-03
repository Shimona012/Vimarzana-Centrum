"""
veritas_eprov / app / investigation.py
========================================
Layer 3 — Real web evidence via Tavily search.

For each claim extracted in Layer 2, searches the live web and returns
structured evidence: real source URLs, real excerpts, stance, reliability.

Also reassesses the credibility score based on actual found evidence.

Get your free Tavily key: app.tavily.com → sign up → API Keys
Free tier: 1000 searches/month, no credit card.

Return shape (injected into CaseFile):
  evidence     : list of real EvidenceItem dicts
  credibility  : updated scores based on real evidence
  search_meta  : { queries_run, sources_found, search_time_ms }
"""

import os, time, requests
from dotenv import load_dotenv
from groq_client import chat_json

load_dotenv()

TAVILY_BASE = "https://api.tavily.com"


# ── public entry point ────────────────────────────────────────────────────────

def investigate_claims(claims: list[dict], dominant_topic: str) -> dict:
    """
    Search the web for evidence on each claim.

    Args:
        claims         : list of Claim dicts (from case_generator)
        dominant_topic : used to focus searches

    Returns:
        {
          evidence     : list of EvidenceItem dicts (real sources)
          search_meta  : { queries_run, sources_found }
          error        : str | None
        }
    """
    api_key = os.getenv("TAVILY_API_KEY", "")
    if not api_key:
        return {
            "evidence":    [],
            "search_meta": {"queries_run": 0, "sources_found": 0},
            "error":       (
                "TAVILY_API_KEY not set. "
                "Get a free key at app.tavily.com — no credit card needed. "
                "1000 searches/month free."
            ),
        }

    t0 = time.time()
    all_evidence = []
    queries_run = 0

    # investigate top-priority claims first (already sorted by priority desc)
    top_claims = [c for c in claims if c.get("checkable", True)][:6]

    for claim in top_claims:
        results = _search_claim(claim["text"], dominant_topic, api_key)
        queries_run += 1
        if results:
            evidence_items = _assess_evidence(results, claim)
            all_evidence.extend(evidence_items)

    # deduplicate by URL
    seen = set()
    deduped = []
    for e in all_evidence:
        if e["source_url"] not in seen:
            seen.add(e["source_url"])
            deduped.append(e)

    # cap at 8 evidence items, mix stances
    final = _balance_stances(deduped, max_items=8)

    elapsed = int((time.time() - t0) * 1000)

    return {
        "evidence":    final,
        "search_meta": {
            "queries_run":    queries_run,
            "sources_found":  len(final),
            "search_time_ms": elapsed,
        },
        "error": None,
    }


# ── Tavily search ─────────────────────────────────────────────────────────────

def _search_claim(claim_text: str, topic: str, api_key: str) -> list[dict]:
    """
    Search Tavily for evidence on a single claim.
    Uses both the claim text and a variant without opinion language.
    """
    try:
        resp = requests.post(
            f"{TAVILY_BASE}/search",
            json={
                "api_key":              api_key,
                "query":                claim_text[:200],
                "search_depth":         "basic",
                "include_answer":       False,
                "include_raw_content":  False,
                "max_results":          5,
                "include_domains":      [],
                "exclude_domains":      [
                    "pinterest.com", "instagram.com", "tiktok.com",
                    "twitter.com", "x.com", "facebook.com",
                ],
            },
            timeout=15,
        )
        resp.raise_for_status()
        return resp.json().get("results", [])
    except Exception:
        return []


# ── stance assessment via Groq ────────────────────────────────────────────────

def _assess_evidence(results: list[dict], claim: dict) -> list[dict]:
    """
    Use Groq to assess each search result's stance toward the claim
    and estimate source reliability.
    """
    if not results:
        return []

    # Build a compact summary for the model
    snippets = "\n\n".join([
        f"SOURCE {i+1}:\n"
        f"Title: {r.get('title','')}\n"
        f"URL: {r.get('url','')}\n"
        f"Excerpt: {r.get('content','')[:300]}"
        for i, r in enumerate(results)
    ])

    try:
        assessed_raw = chat_json([
            {"role": "system", "content": (
                "You are a source analyst for a fact-checking platform. "
                "For each source, determine whether it supports, opposes, or is neutral "
                "toward the given claim. Assess source reliability (1-5) based on domain "
                "quality (academic/gov/major news = 4-5, blog/unknown = 1-2). "
                "Return JSON only — a single object with a 'sources' array."
            )},
            {"role": "user", "content": (
                f"Claim: {claim['text']}\n\n"
                f"Sources:\n{snippets}\n\n"
                "Return this exact JSON structure:\n"
                "{\n"
                '  "sources": [\n'
                "    {\n"
                '      "source_idx": 1,\n'
                '      "stance": "supporting|opposing|neutral",\n'
                '      "reliability": 3,\n'
                '      "key_excerpt": "most relevant sentence from this source (max 120 chars)"\n'
                "    }\n"
                "  ]\n"
                "}"
            )},
        ], temperature=0.1, max_tokens=800)

        # extract the sources array — always wrapped now
        if isinstance(assessed_raw, dict):
            assessed = assessed_raw.get("sources", [])
        elif isinstance(assessed_raw, list):
            assessed = assessed_raw  # fallback if model still returns bare array
        else:
            assessed = []

    except Exception:
        # fallback: mark all as neutral with mid reliability
        assessed = [
            {"source_idx": i+1, "stance": "neutral", "reliability": 3, "key_excerpt": ""}
            for i in range(len(results))
        ]

    # merge assessment back with search results
    evidence = []
    for a in assessed:
        idx = a.get("source_idx", 1) - 1
        if 0 <= idx < len(results):
            r = results[idx]
            evidence.append({
                "id":          f"ev_{hash(r.get('url',''))%10000:04d}",
                "source_name": _domain_name(r.get("url", "")),
                "source_url":  r.get("url", "#"),
                "reliability": max(1, min(5, int(a.get("reliability", 3)))),
                "stance":      a.get("stance", "neutral"),
                "excerpt":     (
                    a.get("key_excerpt") or
                    r.get("content", "")[:200]
                ).strip(),
                "date":        r.get("published_date", "")[:7] if r.get("published_date") else "",
            })

    return evidence


# ── helpers ───────────────────────────────────────────────────────────────────

def _domain_name(url: str) -> str:
    """Extract clean domain name from URL for display."""
    import re
    m = re.search(r"https?://(?:www\.)?([^/]+)", url)
    if m:
        domain = m.group(1)
        # title-case short domain names
        parts = domain.split(".")
        if parts:
            return parts[0].replace("-", " ").title()
    return url[:30] if url else "Unknown source"


def _balance_stances(evidence: list[dict], max_items: int = 8) -> list[dict]:
    """
    Ensure we don't return all-supporting or all-opposing evidence.
    Try to keep a mix of stances.
    """
    supporting = [e for e in evidence if e["stance"] == "supporting"]
    opposing   = [e for e in evidence if e["stance"] == "opposing"]
    neutral    = [e for e in evidence if e["stance"] == "neutral"]

    # sort each by reliability desc
    for lst in [supporting, opposing, neutral]:
        lst.sort(key=lambda e: e["reliability"], reverse=True)

    # interleave stances
    result = []
    iters = [iter(supporting), iter(opposing), iter(neutral)]
    while len(result) < max_items:
        added = False
        for it in iters:
            try:
                result.append(next(it))
                if len(result) >= max_items:
                    break
                added = True
            except StopIteration:
                pass
        if not added:
            break

    return result[:max_items]
