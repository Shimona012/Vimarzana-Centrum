"""
veritas_eprov / app / case_schema.py
=====================================
The single source of truth for the CaseFile JSON schema.

Every pipeline stage reads/writes this shape.
The frontend renders exclusively from this shape — no hardcoding anywhere.

CaseFile is a dataclass with a .to_dict() / .from_dict() for JSON transport.
"""

from dataclasses import dataclass, field, asdict
from typing import Literal
import uuid, datetime


# ── sub-types ──────────────────────────────────────────────────────────────────

@dataclass
class CredibilityScore:
    score: int                      # 0-100
    verdict: str                    # one-line verdict e.g. "Contested — mixed evidence"
    reasoning: str                  # 2-3 sentence explanation
    source_quality: int             # 0-100
    cross_source_consensus: int     # 0-100
    methodological_rigour: int      # 0-100
    claim_precision: int            # 0-100
    supporting_pct: int             # % of evidence supporting
    opposing_pct: int               # % of evidence opposing
    neutral_pct: int                # % of evidence neutral


@dataclass
class Claim:
    id: str
    text: str                       # clear self-contained statement
    original_excerpt: str           # verbatim from source
    type: Literal["statistical","causal","event","entity","general"]
    entities: list[str]             # named people / orgs / places
    has_number: bool
    priority: int                   # 1-10


@dataclass
class EvidenceItem:
    id: str
    source_name: str                # e.g. "BMJ", "Reuters"
    source_url: str
    reliability: int                # 1-5 dots
    stance: Literal["supporting","opposing","neutral"]
    excerpt: str                    # key quote / summary from this source
    date: str                       # publication date or ""


@dataclass
class Contradiction:
    id: str
    label: str                      # short label e.g. "Magnitude conflict"
    source_a_label: str
    source_a_text: str
    source_b_label: str
    source_b_text: str


@dataclass
class PerspectiveGroup:
    stance: Literal["supporting","opposing","contextual"]
    items: list[dict]               # [{text, who}]


@dataclass
class StickyNote:
    text: str                       # handwritten-style note content
    color: str                      # hex e.g. "#f5e96a"
    text_color: str                 # hex e.g. "#3a3000"
    pin_color: str                  # hex e.g. "#c0392b"
    rotation: float                 # degrees, e.g. 2.5
    author: str                     # initials e.g. "A.I."


@dataclass
class Photo:
    id: str
    label: str                      # e.g. "Exhibit A — Source Document"
    caption: str
    icon: str                       # emoji placeholder e.g. "📄"
    exhibit: str                    # e.g. "EXHIBIT A"


@dataclass
class CorkboardPin:
    label: str                      # e.g. "Lead source"
    text: str
    pin_color: Literal["red","blue","green","amber"]
    rotation: float


@dataclass
class FollowUpQuestion:
    number: str                     # "01", "02" …
    text: str


@dataclass
class CaseFile:
    # ── meta ──────────────────────────────────────────────────────────────────
    case_id: str
    created_at: str
    status: Literal["open","closed","pending"]
    category: str                   # e.g. "Food Science", "Politics"
    source_type: str                # from ingestion: url | text | pdf | image | audio | video
    source_label: str               # URL or filename

    # ── subject ───────────────────────────────────────────────────────────────
    subject: str                    # one-sentence subject of investigation
    source_summary: str             # what the source text is about
    dominant_topic: str

    # ── credibility ───────────────────────────────────────────────────────────
    credibility: CredibilityScore

    # ── claims ────────────────────────────────────────────────────────────────
    claims: list[Claim]

    # ── evidence ──────────────────────────────────────────────────────────────
    evidence: list[EvidenceItem]

    # ── analysis ──────────────────────────────────────────────────────────────
    contradictions: list[Contradiction]
    perspectives: list[PerspectiveGroup]
    consensus_summary: str          # paragraph synthesising consensus

    # ── UI furniture ──────────────────────────────────────────────────────────
    sticky_notes: list[StickyNote]
    photos: list[Photo]
    corkboard_pins: list[CorkboardPin]
    follow_up_questions: list[FollowUpQuestion]

    # ── pages ─────────────────────────────────────────────────────────────────
    # Each page is { tab: str, sections: [str] }
    # sections reference which data blocks appear on that page
    # values: "header" | "credibility" | "claims" | "evidence" |
    #         "contradictions" | "perspectives" | "consensus" |
    #         "follow_up" | "signature"
    pages: list[dict]

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "CaseFile":
        d["credibility"]   = CredibilityScore(**d["credibility"])
        d["claims"]        = [Claim(**c) for c in d["claims"]]
        d["evidence"]      = [EvidenceItem(**e) for e in d["evidence"]]
        d["contradictions"]= [Contradiction(**c) for c in d["contradictions"]]
        d["perspectives"]  = [PerspectiveGroup(**p) for p in d["perspectives"]]
        d["sticky_notes"]  = [StickyNote(**s) for s in d["sticky_notes"]]
        d["photos"]        = [Photo(**p) for p in d["photos"]]
        d["corkboard_pins"]= [CorkboardPin(**p) for p in d["corkboard_pins"]]
        d["follow_up_questions"] = [FollowUpQuestion(**q) for q in d["follow_up_questions"]]
        return cls(**d)


# ── factory ───────────────────────────────────────────────────────────────────

def new_case_id() -> str:
    n = str(uuid.uuid4().int)[:4]
    y = datetime.datetime.now().year
    return f"INV-{y}-{n.zfill(4)}"

def now_iso() -> str:
    return datetime.datetime.now().strftime("%d %b %Y %H:%M")
