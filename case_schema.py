"""
vimarzana_centrum / case_schema.py
==================================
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
    score: int = 50                 # 0-100 individual credibility score
    verdict: str = "Unverified"     # individual claim verdict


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
    search_query: str = ""          # 2-4 word query tailored for this exhibit
    image_url: str | None = None
    image_query: str = ""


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
    is_public: bool = False

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "CaseFile":
        c = dict(d)
        c["credibility"]   = CredibilityScore(**{k: v for k, v in c.get("credibility", {}).items() if k in CredibilityScore.__dataclass_fields__})
        c["claims"]        = [Claim(**{k: v for k, v in item.items() if k in Claim.__dataclass_fields__}) for item in c.get("claims", [])]
        c["evidence"]      = [EvidenceItem(**{k: v for k, v in item.items() if k in EvidenceItem.__dataclass_fields__}) for item in c.get("evidence", [])]
        c["contradictions"]= [Contradiction(**{k: v for k, v in item.items() if k in Contradiction.__dataclass_fields__}) for item in c.get("contradictions", [])]
        c["perspectives"]  = [PerspectiveGroup(**{k: v for k, v in item.items() if k in PerspectiveGroup.__dataclass_fields__}) for item in c.get("perspectives", [])]
        c["sticky_notes"]  = [StickyNote(**{k: v for k, v in item.items() if k in StickyNote.__dataclass_fields__}) for item in c.get("sticky_notes", [])]
        c["photos"]        = [Photo(**{k: v for k, v in item.items() if k in Photo.__dataclass_fields__}) for item in c.get("photos", [])]
        c["corkboard_pins"]= [CorkboardPin(**{k: v for k, v in item.items() if k in CorkboardPin.__dataclass_fields__}) for item in c.get("corkboard_pins", [])]
        c["follow_up_questions"] = [FollowUpQuestion(**{k: v for k, v in item.items() if k in FollowUpQuestion.__dataclass_fields__}) for item in c.get("follow_up_questions", [])]
        return cls(**{k: v for k, v in c.items() if k in cls.__dataclass_fields__})


# ── factory ───────────────────────────────────────────────────────────────────

def new_case_id() -> str:
    n = uuid.uuid4().hex[:4].upper()
    y = datetime.datetime.now().year
    return f"INV-{y}-{n}"

def now_iso() -> str:
    return datetime.datetime.now().strftime("%d %b %Y %H:%M")
