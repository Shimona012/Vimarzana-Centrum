"""
demo_case.py
============
Zero-API sample case dossier for first-time visitors (`INV-2026-DEMO`).
Demonstrates multi-source comparison, claim disaggregation, contradictions,
perspectives, sticky notes, corkboard pins, Wikimedia exhibits, and PDF export
without consuming Groq or Tavily API quota.
"""

from copy import deepcopy

DEMO_CASE_ID = "INV-2026-DEMO"

_DEMO_CASE = {
    "case_id": DEMO_CASE_ID,
    "created_at": "2026-05-14T10:30:00Z",
    "status": "open",
    "subject": "Verification of conflicting municipal and independent audit claims on Ward 4 tap-water lead levels",
    "source_summary": (
        "Three competing May dispatches disagree on why Ward 4 tap water turned discolored, "
        "whether lead levels breached the 15 ppb federal action threshold, and how long service was disrupted."
    ),
    "dominant_topic": "Municipal water safety",
    "category": "Environment",
    "source_type": "multi",
    "source_label": "3 sources",
    "multi_sources": [
        {"label": "Municipal Water Bulletin (May 12)", "type": "text"},
        {"label": "Independent Residents Audit (May 13)", "type": "text"},
        {"label": "Contractor Press Release (May 14)", "type": "text"},
    ],
    "is_public": True,
    "credibility": {
        "score": 44,
        "verdict": "Contested — primary municipal bulletin and independent audit report irreconcilable lead and duration figures",
        "reasoning": (
            "Independent 18-home kitchen-tap samples report a 27 ppb mean lead concentration, "
            "contradicting both the municipal 3 ppb baseline and the contractor's denial of heavy-metal release. "
            "Federal EPA and CDC corrosion guidance confirms pressure transients and valve ruptures can mobilize pipe scale."
        ),
        "source_quality": 62,
        "cross_source_consensus": 28,
        "methodological_rigour": 48,
        "claim_precision": 78,
        "supporting_pct": 38,
        "opposing_pct": 44,
        "neutral_pct": 18,
    },
    "claims": [
        {
            "id": "claim_1",
            "text": "Independent Ward 4 kitchen-tap testing across 18 homes found mean lead levels of 27 ppb.",
            "original_excerpt": "Kitchen-tap tests collected from 18 homes in Ward 4 between 14:00 and 19:00 showed mean lead levels of 27 ppb.",
            "type": "statistical",
            "entities": ["Ward 4", "27 ppb"],
            "has_number": True,
            "priority": 10,
            "score": 52,
            "verdict": "Contested",
        },
        {
            "id": "claim_2",
            "text": "Municipal Ward 4 testing recorded an average lead level of 3 ppb, below the 15 ppb EPA action level.",
            "original_excerpt": "Total lead samples averaged 3 ppb, well below the 15 ppb action threshold.",
            "type": "statistical",
            "entities": ["Ward 4", "EPA"],
            "has_number": True,
            "priority": 9,
            "score": 46,
            "verdict": "Contested",
        },
        {
            "id": "claim_3",
            "text": "A subcontractor valve rupture near the Ward 4 pumping station caused backflow at 05:30.",
            "original_excerpt": "A subcontractor valve rupture triggered backflow at 05:30 near Ward 4 pumping station.",
            "type": "event",
            "entities": ["Ward 4 pumping station"],
            "has_number": False,
            "priority": 8,
            "priority_note": "Corroborates timing conflict",
            "score": 68,
            "verdict": "Supported",
        },
        {
            "id": "claim_4",
            "text": "Discolored water in Ward 4 contained only harmless iron sediment with zero heavy-metal mobilization.",
            "original_excerpt": "Company engineers deny any heavy-metal contamination and attribute discoloration solely to harmless iron sediment.",
            "type": "causal",
            "entities": ["Ward 4"],
            "has_number": False,
            "priority": 7,
            "score": 30,
            "verdict": "Contested",
        },
    ],
    "evidence": [
        {
            "id": "ev_001",
            "source_name": "U.S. EPA Lead and Copper Rule",
            "source_url": "https://www.epa.gov/ground-water-and-drinking-water/basic-information-about-lead-drinking-water",
            "reliability": 5,
            "stance": "neutral",
            "excerpt": "Sets the federal lead action level at 15 ppb in 90th-percentile tap samples; acute disturbance of distribution lines can elevate particulate lead.",
            "date": "2024",
        },
        {
            "id": "ev_002",
            "source_name": "CDC — Lead in Drinking Water",
            "source_url": "https://www.cdc.gov/lead-prevention/prevention/drinking-water.html",
            "reliability": 5,
            "stance": "supporting",
            "excerpt": "Notes that construction, main breaks, or sudden pressure changes dislodge lead-bearing scale inside service lines even when treated source water is lead-free.",
            "date": "2024",
        },
        {
            "id": "ev_003",
            "source_name": "World Health Organization — Lead Poisoning",
            "source_url": "https://www.who.int/news-room/fact-sheets/detail/lead-poisoning-and-health",
            "reliability": 5,
            "stance": "neutral",
            "excerpt": "Establishes that there is no known safe blood lead threshold and recommends flushing stagnant service lines after distribution disturbances.",
            "date": "2024",
        },
        {
            "id": "ev_004",
            "source_name": "American Water Works Association",
            "source_url": "https://www.awwa.org/Resources-Tools/Resource-Topics/Water-Quality",
            "reliability": 4,
            "stance": "supporting",
            "excerpt": "Distribution flushing protocols require post-event verification at consumer taps rather than pumping-station grab samples alone to rule out localized sediment spikes.",
            "date": "2024",
        },
        {
            "id": "ev_005",
            "source_name": "EPA — Drinking Water Quality & Iron Bacteria",
            "source_url": "https://www.epa.gov/sdwa/secondary-drinking-water-standards-guidance-nuisance-chemicals",
            "reliability": 5,
            "stance": "opposing",
            "excerpt": "Iron sediment often accounts for reddish discoloration, yet visual clarity or iron presence alone cannot exclude co-released lead particulate without certified ICP-MS lab assays.",
            "date": "2023",
        },
        {
            "id": "ev_006",
            "source_name": "Municipal Operations Log Context",
            "source_url": "https://www.epa.gov/dwreginfo/lead-and-copper-rule",
            "reliability": 4,
            "stance": "opposing",
            "excerpt": "Compliance sampling during routine flushing windows differs methodologically from first-draw consumer tap testing following pressure-loss incidents.",
            "date": "2024",
        },
    ],
    "contradictions": [
        {
            "id": "con_1",
            "label": "Measured lead concentration (3 ppb vs 27 ppb)",
            "source_a_label": "Municipal Water Bulletin",
            "source_a_text": "Reports average lead concentration of 3 ppb across routine morning sampling, well below the 15 ppb action threshold.",
            "source_b_label": "Independent Residents Audit",
            "source_b_text": "Reports 27 ppb mean lead concentration across 18 Ward 4 homes sampled that same afternoon.",
        },
        {
            "id": "con_2",
            "label": "Cause & restoration window (Routine flush by 12:00 vs Valve rupture until 22:30)",
            "source_a_label": "Municipal Bulletin vs Residents Audit",
            "source_a_text": "Claims minor turbidity from scheduled 06:00–09:00 flushing resolved by noon.",
            "source_b_label": "Contractor & Residents",
            "source_b_text": "Contractor admits a 05:30 valve rupture caused backflow; residents document outage through 22:30.",
        },
    ],
    "perspectives": [
        {
            "stance": "supporting",
            "items": [
                {
                    "text": "Pressure transients from the 05:30 valve rupture plausibly dislodged pipe scale, explaining both extended outage and elevated afternoon tap lead readings.",
                    "who": "Residents Audit & EPA Corrosion Guidance",
                },
                {
                    "text": "Consumer tap first-draw sampling captures household service-line release that pumping-station tests miss.",
                    "who": "Independent Water Engineers",
                },
            ],
        },
        {
            "stance": "opposing",
            "items": [
                {
                    "text": "Unaccredited field kits or unfiltered particulate sediment could overstate dissolved lead compared with certified municipal ICP-MS assays.",
                    "who": "Utility Compliance Engineers",
                },
                {
                    "text": "Red-brown turbidity frequently reflects benign ferric oxide mobilization rather than dissolved toxic metals.",
                    "who": "Subcontractor Engineering Team",
                },
            ],
        },
        {
            "stance": "contextual",
            "items": [
                {
                    "text": "EPA 15 ppb is a regulatory 90th-percentile threshold under standard first-draw protocol, not a clean bill of health after hydraulic backflow.",
                    "who": "Federal Drinking Water Standards",
                },
                {
                    "text": "Without chain-of-custody lab sheets from both sampling batches, neither figure alone resolves whether the 27 ppb reading persisted post-flush.",
                    "who": "Methodological Context",
                },
            ],
        },
    ],
    "consensus_summary": (
        "Evidence points to a real 05:30 hydraulic disturbance that municipal communications initially framed as routine flushing. "
        "However, the ninefold gap between municipal (3 ppb) and resident-audit (27 ppb) lead results cannot be reconciled without "
        "inspecting sampling locations, filtration, and accredited lab chain-of-custody records."
    ),
    "sticky_notes": [
        {
            "text": "Ask utility for exact time-stamped SCADA pressure logs at Ward 4 station between 05:15 and 09:00.\n\n— J.K.",
            "color": "#f5e96a",
            "text_color": "#3a3000",
            "pin_color": "#c0392b",
            "rotation": 2.2,
            "author": "J.K.",
        },
        {
            "text": "Verify whether the 18-home audit used EPA Method 200.8 ICP-MS lab bottles or handheld colorimetric strips.\n\n— M.R.",
            "color": "#b8f0a0",
            "text_color": "#1a330a",
            "pin_color": "#1a5c2a",
            "rotation": -1.8,
            "author": "M.R.",
        },
        {
            "text": "Municipal 3 ppb matches station outflow, whereas contractor admits backflow at 05:30 — compare pre- vs post-flush taps.\n\n— S.B.",
            "color": "#a8d0f8",
            "text_color": "#0e2240",
            "pin_color": "#1a2e5c",
            "rotation": 1.4,
            "author": "S.B.",
        },
        {
            "text": "Outage discrepancy: official bulletin says noon, residents report 22:30. Check street-level shutoff repair tickets.\n\n— D.V.",
            "color": "#ffc8a0",
            "text_color": "#3d1a00",
            "pin_color": "#8b5e0a",
            "rotation": -2.4,
            "author": "D.V.",
        },
    ],
    "photos": [
        {
            "id": "photo_1",
            "label": "Exhibit A — Municipal Water Distribution Pipe",
            "caption": "Corroded iron/lead-era distribution piping subject to hydraulic backflow scale release.",
            "icon": "🔬",
            "exhibit": "EXHIBIT A",
            "search_query": "Lead service line",
            "image_url": "https://upload.wikimedia.org/wikipedia/commons/thumb/f/f1/Lead_service_pipe.jpg/640px-Lead_service_pipe.jpg",
            "image_query": "Lead service line",
        },
        {
            "id": "photo_2",
            "label": "Exhibit B — Atomic Spectroscopy Laboratory",
            "caption": "Certified ICP-MS bench testing required to verify ppb lead concentrations.",
            "icon": "🧪",
            "exhibit": "EXHIBIT B",
            "search_query": "Inductively coupled plasma mass spectrometry",
            "image_url": "https://upload.wikimedia.org/wikipedia/commons/thumb/e/e5/ICP-MS_instrument.jpg/640px-ICP-MS_instrument.jpg",
            "image_query": "Inductively coupled plasma mass spectrometry",
        },
        {
            "id": "photo_3",
            "label": "Exhibit C — Water Pumping Station Valve",
            "caption": "Industrial pumping gate valve assembly comparable to the Ward 4 station.",
            "icon": "📊",
            "exhibit": "EXHIBIT C",
            "search_query": "Gate valve water main",
            "image_url": "https://upload.wikimedia.org/wikipedia/commons/thumb/3/3e/Water_main_valve.jpg/640px-Water_main_valve.jpg",
            "image_query": "Gate valve water main",
        },
        {
            "id": "photo_4",
            "label": "Exhibit D — Tap Water Sample Collection",
            "caption": "First-draw kitchen tap sample bottles collected for heavy-metal verification.",
            "icon": "📄",
            "exhibit": "EXHIBIT D",
            "search_query": "Drinking water tap",
            "image_url": "https://upload.wikimedia.org/wikipedia/commons/thumb/2/29/Kitchen_faucet_running_water.jpg/640px-Kitchen_faucet_running_water.jpg",
            "image_query": "Drinking water tap",
        },
    ],
    "corkboard_pins": [
        {"label": "VERDICT", "text": "Contested (44/100) — major 3 ppb vs 27 ppb lab gap", "pin_color": "red", "rotation": -2.0},
        {"label": "VALVE EVENT", "text": "Contractor admits 05:30 valve rupture near pumping station", "pin_color": "amber", "rotation": 1.8},
        {"label": "METHOD CHECK", "text": "Compare station grab samples against 18 first-draw home taps", "pin_color": "blue", "rotation": -1.2},
        {"label": "EPA THRESHOLD", "text": "Federal action threshold is 15 ppb (90th percentile)", "pin_color": "green", "rotation": 2.4},
        {"label": "TIMELINE GAP", "text": "12:00 official restoration vs 22:30 resident outage reports", "pin_color": "red", "rotation": -1.5},
        {"label": "NEXT RECORD", "text": "Request ELAP/NELAP accredited ICP-MS chain-of-custody PDF", "pin_color": "blue", "rotation": 1.1},
    ],
    "follow_up_questions": [
        {"number": "01", "text": "What EPA accreditation did the laboratory testing the 18 Ward 4 homes hold, and were samples filtered or unfiltered?"},
        {"number": "02", "text": "Where were the municipal 3 ppb samples collected relative to the ruptured Ward 4 pumping station valve?"},
        {"number": "03", "text": "What did municipal pressure-transient logs show between 05:30 and 09:00 on May 12?"},
        {"number": "04", "text": "Did subsequent 48-hour post-flush tests return Ward 4 tap water lead below 15 ppb?"},
    ],
    "pages": [
        {"tab": "Overview", "sections": ["header", "credibility", "claims"]},
        {"tab": "Evidence", "sections": ["evidence", "contradictions"]},
        {"tab": "Analysis", "sections": ["perspectives", "consensus", "follow_up", "signature"]},
    ],
}


def get_demo_case() -> dict:
    """Return a clean copy of the hardcoded sample case dossier."""
    return deepcopy(_DEMO_CASE)
