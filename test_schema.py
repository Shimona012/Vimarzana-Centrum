"""
tests/test_schema.py
Run: pytest tests/ -v
"""
from case_schema import (
    CaseFile, CredibilityScore, Claim, EvidenceItem,
    Contradiction, PerspectiveGroup, StickyNote, Photo,
    CorkboardPin, FollowUpQuestion, new_case_id, now_iso
)
from case_generator import _str, _int, _enum, _truncate, _build


# ── schema ────────────────────────────────────────────────────────────────────

def test_case_id_format():
    cid = new_case_id()
    assert cid.startswith(("INV-", "VE-"))
    assert len(cid) in (12, 13)

def test_now_iso_not_empty():
    assert len(now_iso()) > 0

def test_credibility_score_fields():
    c = CredibilityScore(
        score=62, verdict="Contested", reasoning="Mixed evidence.",
        source_quality=70, cross_source_consensus=45,
        methodological_rigour=55, claim_precision=40,
        supporting_pct=35, opposing_pct=40, neutral_pct=25
    )
    assert c.score == 62
    assert c.supporting_pct + c.opposing_pct + c.neutral_pct == 100

def test_casefile_to_dict_roundtrip():
    cf = _build(_minimal_raw(), "text", "test")
    d = cf.to_dict()
    assert isinstance(d, dict)
    assert d["case_id"].startswith(("INV-", "VE-"))
    assert len(d["claims"]) == 1
    assert len(d["pages"]) == 3

def test_casefile_from_dict():
    cf = _build(_minimal_raw(), "text", "test")
    d = cf.to_dict()
    cf2 = CaseFile.from_dict(d)
    assert cf2.case_id == cf.case_id
    assert len(cf2.claims) == len(cf.claims)


# ── generator helpers ─────────────────────────────────────────────────────────

def test_str_helper():
    assert _str("hello") == "hello"
    assert _str(None) == ""
    assert _str("  spaced  ") == "spaced"

def test_int_helper():
    assert _int(5) == 5
    assert _int("7") == 7
    assert _int(None, 99) == 99
    assert _int("not a number", 0) == 0

def test_enum_helper():
    assert _enum("supporting", ["supporting","opposing","neutral"], "neutral") == "supporting"
    assert _enum("garbage",    ["supporting","opposing","neutral"], "neutral") == "neutral"
    assert _enum(None,         ["a","b"], "b") == "b"

def test_truncate_short():
    t = "word " * 50
    assert _truncate(t, 200).strip() == t.strip()

def test_truncate_long():
    t = "word " * 10000
    result = _truncate(t, 500)
    assert len(result.split()) <= 510
    assert "[Truncated]" in result

def test_build_with_minimal_raw():
    cf = _build(_minimal_raw(), "url", "https://example.com")
    assert cf.source_type == "url"
    assert cf.source_label == "https://example.com"
    assert cf.credibility.score == 50
    assert len(cf.claims) == 1
    assert cf.claims[0].type == "general"
    assert len(cf.evidence) == 1
    assert cf.evidence[0].stance == "supporting"
    assert len(cf.perspectives) == 3
    assert len(cf.pages) == 3

def test_build_invalid_stance_defaults():
    raw = _minimal_raw()
    raw["evidence"][0]["stance"] = "unknown_stance"
    cf = _build(raw, "text", "test")
    assert cf.evidence[0].stance == "neutral"

def test_build_invalid_claim_type_defaults():
    raw = _minimal_raw()
    raw["claims"][0]["type"] = "nonsense"
    cf = _build(raw, "text", "test")
    assert cf.claims[0].type == "general"

def test_build_reliability_clamped():
    raw = _minimal_raw()
    raw["evidence"][0]["reliability"] = 99
    cf = _build(raw, "text", "test")
    assert cf.evidence[0].reliability == 5

def test_build_skips_empty_claims():
    raw = _minimal_raw()
    raw["claims"].append({"text": "", "priority": 9})
    cf = _build(raw, "text", "test")
    assert len(cf.claims) == 1  # empty one skipped

def test_result_keys_complete():
    cf = _build(_minimal_raw(), "text", "test")
    d = cf.to_dict()
    required = [
        "case_id","created_at","status","category",
        "source_type","source_label","subject","source_summary",
        "dominant_topic","credibility","claims","evidence",
        "contradictions","perspectives","consensus_summary",
        "sticky_notes","photos","corkboard_pins",
        "follow_up_questions","pages"
    ]
    for key in required:
        assert key in d, f"Missing key: {key}"


# ── helpers ───────────────────────────────────────────────────────────────────

def _minimal_raw():
    return {
        "subject":        "Test investigation subject",
        "source_summary": "A test source about something.",
        "dominant_topic": "testing",
        "category":       "Test",
        "status":         "open",
        "credibility": {
            "score": 50, "verdict": "Contested", "reasoning": "Mixed.",
            "source_quality": 50, "cross_source_consensus": 50,
            "methodological_rigour": 50, "claim_precision": 50,
            "supporting_pct": 33, "opposing_pct": 34, "neutral_pct": 33
        },
        "claims": [{
            "id": "claim_001", "text": "The earth is round.",
            "original_excerpt": "earth is round",
            "type": "general", "entities": [],
            "has_number": False, "priority": 7
        }],
        "evidence": [{
            "id": "ev_001", "source_name": "Test Source",
            "source_url": "https://test.com", "reliability": 3,
            "stance": "supporting", "excerpt": "Evidence text here.", "date": "2024"
        }],
        "contradictions": [],
        "perspectives": [
            {"stance": "supporting", "items": [{"text": "Supports it", "who": "Scientists"}]},
            {"stance": "opposing",   "items": [{"text": "Opposes it",  "who": "Critics"}]},
            {"stance": "contextual", "items": [{"text": "Context",     "who": "Observers"}]},
        ],
        "consensus_summary": "The consensus is generally positive.",
        "sticky_notes": [{
            "text": "Check this\n\n— A.I.", "color": "#f5e96a",
            "text_color": "#3a3000", "pin_color": "#c0392b",
            "rotation": 2.5, "author": "A.I."
        }],
        "photos": [{
            "id": "photo_001", "label": "Exhibit A — Document",
            "caption": "Primary source document.", "icon": "📄", "exhibit": "EXHIBIT A"
        }],
        "corkboard_pins": [{
            "label": "Lead source", "text": "Primary reference.",
            "pin_color": "red", "rotation": -1.5
        }],
        "follow_up_questions": [{"number": "01", "text": "What else should we investigate?"}],
        "pages": [
            {"tab": "Overview",  "sections": ["header", "credibility", "claims"]},
            {"tab": "Evidence",  "sections": ["evidence", "contradictions"]},
            {"tab": "Analysis",  "sections": ["perspectives", "consensus", "follow_up", "signature"]},
        ]
    }


if __name__ == "__main__":
    passed = 0
    failed = 0
    current_module = __import__(__name__)
    for name in dir(current_module):
        if name.startswith("test_"):
            fn = getattr(current_module, name)
            if callable(fn):
                try:
                    fn()
                    passed += 1
                except Exception as e:
                    print(f"FAILED: {name}: {e}")
                    failed += 1
    print(f"test_schema result: {passed} passed, {failed} failed.")
    if failed > 0:
        import sys
        sys.exit(1)
