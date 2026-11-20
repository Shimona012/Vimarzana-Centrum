"""
pdf_export.py  v13.2
====================
Full case file PDF — includes images, credibility graphs,
evidence charts, and per-claim score badges. Matches UI visually.

Hardened:
- All dynamic values escaped with _xml() to prevent ReportLab XML/HTML injection.
- Exhibit images validated via validate_safe_url() against SSRF and capped at 8MB.
- Vector reliability dots avoid missing-glyph black squares in Courier.
"""

import io, re, html, math, requests
from urllib.parse import urljoin
from PIL import Image as PILImage
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.lib import colors
from reportlab.platypus import (
    SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle,
    HRFlowable, KeepTogether, Image as RLImage
)
from reportlab.lib.enums import TA_LEFT, TA_CENTER, TA_RIGHT
from reportlab.graphics.shapes import Drawing, Rect, String, Circle, Line

from ingestion import validate_safe_url, MAX_IMAGE_PIXELS

# ── colour palette ────────────────────────────────────────────────────────────
C_INK    = colors.HexColor("#1a1208")
C_INK2   = colors.HexColor("#3d2f1a")
C_FADED  = colors.HexColor("#8a7a5a")
C_PAPER  = colors.HexColor("#f5f0e8")
C_PAPER2 = colors.HexColor("#ede8d8")
C_RULE   = colors.HexColor("#c8b89a")
C_AMBER  = colors.HexColor("#8b5e0a")
C_RED    = colors.HexColor("#8b1a1a")
C_GREEN  = colors.HexColor("#1a5c2a")
C_BLUE   = colors.HexColor("#1a2e5c")
C_BLACK  = colors.HexColor("#000000")

W, H = A4
ML, MR, MT, MB = 18*mm, 18*mm, 22*mm, 20*mm
TW = W - ML - MR

_HEADERS = {
    "User-Agent": (
        "VimarzanaCentrum/13.2 (https://vimarzanacentrum.org; "
        "contact: forensics@vimarzanacentrum.org) Python-Requests/ReportLab"
    )
}

_HEX_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")


def _xml(val) -> str:
    """Safely escape text for ReportLab Paragraphs and normalize punctuation."""
    if val is None:
        return ""
    s = str(val)
    s = s.replace("\u201c", '"').replace("\u201d", '"').replace("\u2019", "'").replace("\u2018", "'")
    s = s.replace("\u2014", " - ").replace("\u2013", " - ").replace("\u2022", "*")
    s = s.replace("\xa0", " ")
    # Strip control characters that break XML parsers
    s = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", s)
    return html.escape(s, quote=True)


def _safe_hex_color(val: str, fallback: str = "#f5e96a"):
    s = str(val or "").strip()
    if _HEX_COLOR_RE.match(s):
        return colors.HexColor(s)
    return colors.HexColor(fallback)


# ══════════════════════════════════════════════════════════════════════════════
#  ENTRY POINT
# ══════════════════════════════════════════════════════════════════════════════

def export_pdf(case_dict: dict) -> bytes:
    if not isinstance(case_dict, dict):
        case_dict = {}
    buf = io.BytesIO()
    safe_title = _xml(case_dict.get("case_id", ""))
    doc = SimpleDocTemplate(
        buf, pagesize=A4,
        leftMargin=ML, rightMargin=MR, topMargin=MT, bottomMargin=MB,
        title=f"Vimarzana Centrum - {safe_title}",
        author="Vimarzana Centrum - Investigative Intelligence",
    )
    S = _styles()
    try:
        story = _build(case_dict, S)
        doc.build(
            story,
            onFirstPage  = lambda c, d: _page_template(c, d, case_dict),
            onLaterPages = lambda c, d: _page_template(c, d, case_dict),
        )
        return buf.getvalue()
    except Exception as e:
        import traceback
        traceback.print_exc()
        buf = io.BytesIO()
        doc_err = SimpleDocTemplate(
            buf, pagesize=A4,
            leftMargin=ML, rightMargin=MR, topMargin=MT, bottomMargin=MB,
            title=f"Vimarzana Centrum - {safe_title}",
            author="Vimarzana Centrum - Investigative Intelligence",
        )
        story_err = [
            Paragraph("VIMARZANA CENTRUM — CASE FILE", S["eyebrow"]),
            Paragraph(_xml(case_dict.get("case_id", "")), S["case_id"]),
            Spacer(1, 4*mm),
            Paragraph("<b>Subject:</b> " + _xml(case_dict.get("subject", "")), S["subject"]),
            Paragraph("<b>Summary:</b> " + _xml(case_dict.get("source_summary", "")), S["body"]),
            Spacer(1, 3*mm),
            Paragraph(f"<b>Credibility Score:</b> {int(case_dict.get('credibility', {}).get('score', 0))}%", S["body_bold"]),
            Paragraph("<b>Verdict:</b> " + _xml(case_dict.get("credibility", {}).get("verdict", "")), S["body"]),
            Spacer(1, 3*mm),
            Paragraph("Full formatting encountered an error: " + _xml(str(e)[:200]), S["italic"]),
        ]
        doc_err.build(
            story_err,
            onFirstPage  = lambda c, d: _page_template(c, d, case_dict),
            onLaterPages = lambda c, d: _page_template(c, d, case_dict),
        )
        return buf.getvalue()


# ── page template ─────────────────────────────────────────────────────────────

def _page_template(c, doc, d):
    c.saveState()
    c.setStrokeColor(C_RULE); c.setLineWidth(0.5)
    c.line(ML-4*mm, H-MT, ML-4*mm, MB)
    c.setStrokeColor(C_INK); c.setLineWidth(1)
    c.line(ML, H-MT+5*mm, W-MR, H-MT+5*mm)
    c.setFont("Courier", 7); c.setFillColor(C_FADED)
    c.drawString(ML, H-MT+7*mm, "VIMARZANA CENTRUM - FORENSIC INTELLIGENCE")
    c.drawRightString(W-MR, H-MT+7*mm, str(d.get("case_id", ""))[:40])
    c.setStrokeColor(C_RULE); c.setLineWidth(0.5)
    c.line(ML, MB-5*mm, W-MR, MB-5*mm)
    c.setFont("Courier", 7); c.setFillColor(C_FADED)
    c.drawString(ML, MB-9*mm, "AI Investigative Unit - Evidence Landscape Report")
    c.drawRightString(W-MR, MB-9*mm, f"Page {doc.page}  |  {str(d.get('created_at', ''))[:40]}")
    c.restoreState()


# ── styles ────────────────────────────────────────────────────────────────────

def _styles():
    def s(name, **kw):
        return ParagraphStyle(name, **kw)
    return {
        "eyebrow":   s("eyebrow", fontName="Courier",      fontSize=7,  textColor=C_FADED,  leading=10, spaceAfter=2),
        "case_id":   s("case_id", fontName="Courier-Bold", fontSize=18, textColor=C_INK,    leading=22),
        "subject":   s("subject", fontName="Courier-Bold", fontSize=12, textColor=C_INK,    leading=16, spaceAfter=4),
        "section":   s("section", fontName="Courier-Bold", fontSize=8,  textColor=C_FADED,  leading=10, spaceBefore=8, spaceAfter=4),
        "body":      s("body",    fontName="Courier",      fontSize=9,  textColor=C_INK2,   leading=13, spaceAfter=2),
        "body_bold": s("body_b",  fontName="Courier-Bold", fontSize=9,  textColor=C_INK,    leading=13),
        "italic":    s("italic",  fontName="Courier-Oblique", fontSize=8, textColor=C_FADED, leading=11),
        "verdict":   s("verdict", fontName="Courier-Bold", fontSize=10, textColor=C_INK,    leading=14),
        "reasoning": s("reason",  fontName="Courier",      fontSize=9,  textColor=C_INK2,   leading=13),
        "sig":       s("sig",     fontName="Courier-Bold", fontSize=9,  textColor=C_INK,    leading=12, alignment=TA_RIGHT),
        "sig_sub":   s("sig_sub", fontName="Courier",      fontSize=7,  textColor=C_FADED,  leading=10, alignment=TA_RIGHT),
        "caption":   s("caption", fontName="Courier-Oblique", fontSize=8, textColor=C_FADED, leading=10, alignment=TA_CENTER),
        "center":    s("center",  fontName="Courier",      fontSize=9,  textColor=C_INK2,   leading=13, alignment=TA_CENTER),
    }


# ── story builder ─────────────────────────────────────────────────────────────

def _build(d, S):
    story = []
    sp = lambda n=4: Spacer(1, n*mm)
    hr = lambda col=C_RULE, w=0.5: HRFlowable(width="100%", thickness=w, color=col, spaceAfter=3*mm, spaceBefore=1*mm)

    # ── HEADER ───────────────────────────────────────────────────────────────
    story.append(Paragraph("VIMARZANA CENTRUM - INVESTIGATIVE CASE FILE", S["eyebrow"]))
    story.append(Paragraph(_xml(d.get("case_id", "")), S["case_id"]))
    story.append(Paragraph(
        f"Opened: {_xml(d.get('created_at',''))}  |  Category: {_xml(d.get('category',''))}  |  Source: {_xml(d.get('source_type',''))}",
        S["eyebrow"]
    ))
    story.append(sp(2))

    # stamp row
    stamps = [
        (_xml(d.get("category", "General")), C_RED),
        (_xml(str(d.get("source_type", "text")).upper()), C_BLUE),
        (_xml(str(d.get("status", "open")).upper()), C_GREEN),
    ]
    stamp_tbl = Table(
        [[Paragraph(f'<font color="white"><b>{s}</b></font>', S["eyebrow"]) for s, _ in stamps]],
        colWidths=[TW/3]*3
    )
    stamp_tbl.setStyle(TableStyle(
        [("BACKGROUND", (i, 0), (i, 0), col) for i, (s, col) in enumerate(stamps)] +
        [("ALIGN", (0, 0), (-1, -1), "CENTER"), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
         ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4)]
    ))
    story.append(stamp_tbl)
    story.append(sp(3))
    story.append(hr(C_INK, 1))

    # ── SUBJECT ──────────────────────────────────────────────────────────────
    story.append(_sec("Subject of investigation", S))
    story.append(Paragraph(_xml(d.get("subject", "")), S["subject"]))
    story.append(_box(_xml(d.get("source_summary", "")), S["body"], "FIELD NOTES"))
    story.append(sp(3))

    # ── CREDIBILITY WITH VISUAL RING + BARS ──────────────────────────────────
    story.append(hr())
    story.append(_sec("Credibility assessment", S))
    cred = d.get("credibility", {}) or {}
    story.append(_credibility_block(cred, S, TW))
    story.append(sp(2))

    # consensus strip visual
    story.append(_consensus_strip(cred, TW, S))
    story.append(sp(3))

    # ── EXHIBIT IMAGES ───────────────────────────────────────────────────────
    photos = [p for p in (d.get("photos") or []) if isinstance(p, dict) and p.get("image_url")]
    if photos:
        story.append(hr())
        story.append(_sec("Exhibits & Evidence Artifacts", S))
        story.append(_photo_grid(photos, S, TW))
        story.append(sp(3))

    # ── CLAIMS ───────────────────────────────────────────────────────────────
    claims = [c for c in (d.get("claims") or []) if isinstance(c, dict)]
    if claims:
        story.append(hr())
        story.append(_sec(f"Extracted claims ({len(claims)})", S))
        for i, c in enumerate(claims):
            ctype = str(c.get("type", ""))
            col = C_RED if ctype in ("statistical", "causal") else C_BLUE if ctype == "entity" else C_FADED
            score_val = c.get("score")
            score_badge = ""
            if score_val is not None:
                try:
                    sv = max(0, min(100, int(score_val)))
                except (TypeError, ValueError):
                    sv = 50
                sc_col = C_GREEN if sv >= 65 else C_AMBER if sv >= 40 else C_RED
                v_text = _xml(c.get("verdict", ""))
                score_badge = f'  |  <font color="#{sc_col.hexval()[2:]}"><b>Score: {sv}% ({v_text})</b></font>'
            try:
                prio = int(c.get("priority", 0))
            except (TypeError, ValueError):
                prio = 0
            block = [
                Paragraph(
                    f'<font color="#{col.hexval()[2:]}" size="7"><b>CLAIM {str(i+1).zfill(3)}</b>  {_xml(ctype.upper())}  Priority {prio}/10{score_badge}</font>',
                    S["eyebrow"],
                ),
                Paragraph(_xml(c.get("text", "")), S["body_bold"]),
            ]
            if c.get("original_excerpt"):
                block.append(Paragraph(f'"{_xml(c.get("original_excerpt"))}"', S["italic"]))
            ents = c.get("entities")
            if isinstance(ents, list) and ents:
                block.append(Paragraph(f'Entities: {_xml(", ".join(str(x) for x in ents))}', S["eyebrow"]))
            story.append(KeepTogether(block + [sp(2)]))

    # ── EVIDENCE TABLE + STANCE CHART ────────────────────────────────────────
    evidence = [e for e in (d.get("evidence") or []) if isinstance(e, dict)]
    if evidence:
        story.append(hr())
        story.append(_sec(f"Evidence ({len(evidence)} sources)", S))
        sup = sum(1 for e in evidence if e.get("stance") == "supporting")
        opp = sum(1 for e in evidence if e.get("stance") == "opposing")
        neu = sum(1 for e in evidence if e.get("stance") == "neutral")
        story.append(_stance_chart(sup, opp, neu, TW, S))
        story.append(sp(2))
        story.append(_evidence_table(evidence, S, TW))
        story.append(sp(3))

    # ── CONTRADICTIONS ────────────────────────────────────────────────────────
    contradictions = [con for con in (d.get("contradictions") or []) if isinstance(con, dict)]
    if contradictions:
        story.append(hr())
        story.append(_sec("Contradictions detected", S))
        for con in contradictions:
            story.append(KeepTogether([
                Paragraph(f'<font color="#{C_RED.hexval()[2:]}">! {_xml(con.get("label", "Conflict"))}</font>', S["body_bold"]),
                Table([[
                    Paragraph(f'<b>{_xml(con.get("source_a_label", ""))}</b><br/>{_xml(con.get("source_a_text", ""))}', S["body"]),
                    Paragraph(f'<b>{_xml(con.get("source_b_label", ""))}</b><br/>{_xml(con.get("source_b_text", ""))}', S["body"]),
                ]], colWidths=[TW/2-2*mm, TW/2-2*mm],
                style=[("BACKGROUND", (0, 0), (-1, -1), C_PAPER2), ("BOX", (0, 0), (-1, -1), .5, C_RULE),
                       ("VALIGN", (0, 0), (-1, -1), "TOP"), ("TOPPADDING", (0, 0), (-1, -1), 5),
                       ("BOTTOMPADDING", (0, 0), (-1, -1), 5), ("LEFTPADDING", (0, 0), (-1, -1), 5)]),
                sp(2),
            ]))

    # ── PERSPECTIVE MAP ───────────────────────────────────────────────────────
    perspectives = [p for p in (d.get("perspectives") or []) if isinstance(p, dict)]
    if perspectives:
        story.append(hr())
        story.append(_sec("Perspective map", S))
        story.append(_perspective_table(perspectives, S, TW))
        story.append(sp(3))

    # ── CONSENSUS ────────────────────────────────────────────────────────────
    if d.get("consensus_summary"):
        story.append(hr())
        story.append(_sec("Consensus analysis", S))
        story.append(_box(_xml(d["consensus_summary"]), S["body"], "CONSENSUS"))
        story.append(sp(3))

    # ── FOLLOW-UP ────────────────────────────────────────────────────────────
    questions = [q for q in (d.get("follow_up_questions") or []) if isinstance(q, dict)]
    if questions:
        story.append(hr())
        story.append(_sec("Further lines of inquiry", S))
        for q in questions:
            story.append(Paragraph(f'<b>{_xml(q.get("number", ""))} -</b> {_xml(q.get("text", ""))}', S["body"]))
            story.append(sp(1))
        story.append(sp(2))

    # ── STICKY NOTES SUMMARY ─────────────────────────────────────────────────
    stickies = [s for s in (d.get("sticky_notes") or []) if isinstance(s, dict)]
    if stickies:
        story.append(hr())
        story.append(_sec("Investigator notes", S))
        story.append(_sticky_table(stickies, S, TW))
        story.append(sp(3))

    # ── SIGNATURE ────────────────────────────────────────────────────────────
    story.append(hr(C_INK, 1))
    story.append(sp(2))
    story.append(Paragraph("Vimarzana Centrum", S["sig"]))
    story.append(Paragraph(f"AI Investigative Unit - {_xml(d.get('case_id', ''))} - {_xml(d.get('created_at', ''))}", S["sig_sub"]))

    return story


# ══════════════════════════════════════════════════════════════════════════════
#  VISUAL COMPONENTS
# ══════════════════════════════════════════════════════════════════════════════

def _credibility_block(cred, S, tw):
    try:
        score = max(0, min(100, int(cred.get("score", 0))))
    except (TypeError, ValueError):
        score = 0
    score_col = C_GREEN if score >= 65 else C_AMBER if score >= 40 else C_RED

    ring_d = _score_ring(score, score_col)

    dims = [
        ("Source quality",         cred.get("source_quality", 0)),
        ("Cross-source consensus", cred.get("cross_source_consensus", 0)),
        ("Methodological rigour",  cred.get("methodological_rigour", 0)),
        ("Claim precision",        cred.get("claim_precision", 0)),
    ]
    bar_rows = []
    for label, raw_val in dims:
        try:
            val = max(0, min(100, int(raw_val)))
        except (TypeError, ValueError):
            val = 0
        bc = C_GREEN if val >= 65 else C_AMBER if val >= 40 else C_RED
        bar_rows.append([
            Paragraph(label, S["body"]),
            _bar_drawing(val, bc, tw=tw*0.42),
            Paragraph(f"{val}%", S["body"]),
        ])

    right_content = [
        Paragraph(_xml(cred.get("verdict", "")), S["verdict"]),
        Spacer(1, 2*mm),
        Paragraph(_xml(cred.get("reasoning", "")), S["reasoning"]),
        Spacer(1, 3*mm),
        Table(bar_rows, colWidths=[38*mm, tw*0.42, 14*mm],
              style=[("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                     ("TOPPADDING", (0, 0), (-1, -1), 2),
                     ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
                     ("LEFTPADDING", (0, 0), (-1, -1), 0)]),
    ]

    tbl = Table([[ring_d, right_content]], colWidths=[36*mm, tw-36*mm])
    tbl.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("BACKGROUND", (0, 0), (-1, -1), C_PAPER2),
        ("BOX", (0, 0), (-1, -1), .5, C_RULE),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
    ]))
    return tbl


def _score_ring(score, col):
    """Draw credibility score as a ring using ReportLab Drawing."""
    size = 30*mm
    d = Drawing(size, size)
    cx, cy, r = size/2, size/2, size/2-3
    d.add(Circle(cx, cy, r, fillColor=None, strokeColor=C_RULE, strokeWidth=4))
    angle = 360 * score / 100
    steps = max(2, int(angle / 5))
    for i in range(steps):
        a1 = math.radians(90 - (angle * i / steps))
        a2 = math.radians(90 - (angle * (i+1) / steps))
        x1 = cx + r * math.cos(a1)
        y1 = cy + r * math.sin(a1)
        x2 = cx + r * math.cos(a2)
        y2 = cy + r * math.sin(a2)
        d.add(Line(x1, y1, x2, y2, strokeColor=col, strokeWidth=4))
    d.add(String(cx, cy-3, str(score),
                 fontName="Courier-Bold", fontSize=14,
                 fillColor=col, textAnchor="middle"))
    return d


def _bar_drawing(val, col, tw=60*mm, h=3*mm):
    """Horizontal progress bar as a Drawing."""
    d = Drawing(tw, h)
    d.add(Rect(0, 0, tw, h, fillColor=C_RULE, strokeColor=None))
    if val > 0:
        d.add(Rect(0, 0, tw*val/100, h, fillColor=col, strokeColor=None))
    return d


def _consensus_strip(cred, tw, S):
    try:
        sup = max(0, min(100, int(cred.get("supporting_pct", 33))))
        opp = max(0, min(100, int(cred.get("opposing_pct", 34))))
        neu = max(0, min(100, int(cred.get("neutral_pct", 33))))
    except (TypeError, ValueError):
        sup, opp, neu = 33, 34, 33
    h = 5*mm
    d = Drawing(tw, h)
    x = 0
    for pct, col in [(sup, C_GREEN), (opp, C_RED), (neu, C_BLUE)]:
        w = tw * pct / 100
        d.add(Rect(x, 0, w, h, fillColor=col, strokeColor=None))
        x += w

    legend = Table([[
        Paragraph(f'<font color="#{C_GREEN.hexval()[2:]}">[+]</font> Supporting {sup}%', S["eyebrow"]),
        Paragraph(f'<font color="#{C_RED.hexval()[2:]}">[-]</font> Opposing {opp}%', S["eyebrow"]),
        Paragraph(f'<font color="#{C_BLUE.hexval()[2:]}">[=]</font> Neutral {neu}%', S["eyebrow"]),
    ]], colWidths=[tw/3]*3)

    return KeepTogether([d, Spacer(1, 2*mm), legend])


def _photo_grid(photos, S, tw):
    """Render exhibit photos in a 2-column grid."""
    cols = 2
    col_w = (tw - 6*mm) / cols
    img_h = 45*mm

    rows = []
    row = []
    for i, p in enumerate(photos[:4]):
        img = _fetch_image(p.get("image_url", ""), col_w, img_h)
        cell = [
            img,
            Paragraph(f'<b>{_xml(p.get("exhibit", ""))}</b>', S["caption"]),
            Paragraph(_xml(p.get("label", "")), S["caption"]),
        ]
        row.append(cell)
        if len(row) == cols:
            rows.append(row)
            row = []

    if row:
        while len(row) < cols:
            row.append([Spacer(1, 1*mm), Paragraph("", S["caption"]), Paragraph("", S["caption"])])
        rows.append(row)

    if not rows:
        return Spacer(1, 1*mm)

    tbl = Table(rows, colWidths=[col_w]*cols)
    tbl.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("ALIGN", (0, 0), (-1, -1), "CENTER"),
        ("BOX", (0, 0), (-1, -1), .5, C_RULE),
        ("INNERGRID", (0, 0), (-1, -1), .3, C_RULE),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("BACKGROUND", (0, 0), (-1, -1), C_PAPER2),
    ]))
    return tbl


def _image_placeholder(max_w, max_h):
    d = Drawing(max_w-8*mm, max_h)
    d.add(Rect(0, 0, max_w-8*mm, max_h, fillColor=C_PAPER2, strokeColor=C_RULE, strokeWidth=.5))
    d.add(String((max_w-8*mm)/2, max_h/2, "[ exhibit ]",
                 fontName="Courier", fontSize=8, fillColor=C_FADED, textAnchor="middle"))
    return d


def _fetch_image(url, max_w, max_h):
    """Download and return a ReportLab Image after SSRF validation, or a placeholder on failure."""
    if not url or url == "#":
        return _image_placeholder(max_w, max_h)
    try:
        current = validate_safe_url(str(url))
        resp = None
        for _ in range(4):
            validate_safe_url(current)
            resp = requests.get(current, headers=_HEADERS, timeout=6, stream=True, allow_redirects=False)
            if resp.status_code in (301, 302, 303, 307, 308):
                loc = resp.headers.get("Location", "")
                resp.close()
                if not loc:
                    return _image_placeholder(max_w, max_h)
                current = urljoin(current, loc)
                continue
            break

        if resp is None:
            return _image_placeholder(max_w, max_h)

        with resp:
            resp.raise_for_status()
            chunks = []
            total = 0
            for chunk in resp.iter_content(chunk_size=65536):
                total += len(chunk)
                if total > 8 * 1024 * 1024:
                    return _image_placeholder(max_w, max_h)
                chunks.append(chunk)
            data = b"".join(chunks)

        PILImage.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS
        pil_img = PILImage.open(io.BytesIO(data))
        if pil_img.mode in ("RGBA", "P", "LA"):
            rgb_img = PILImage.new("RGB", pil_img.size, (245, 240, 232))
            rgb_img.paste(pil_img, mask=pil_img.split()[-1] if pil_img.mode in ("RGBA", "LA") else None)
            pil_img = rgb_img
        elif pil_img.mode != "RGB":
            pil_img = pil_img.convert("RGB")

        # Resize high-res exhibit images for compact archival PDF size & fast streaming
        pil_img.thumbnail((800, 600))

        buf = io.BytesIO()
        pil_img.save(buf, format="JPEG", quality=82, optimize=True)
        buf.seek(0)

        img = RLImage(buf, width=max_w-8*mm, height=max_h)
        img.hAlign = "CENTER"
        return img
    except Exception:
        return _image_placeholder(max_w, max_h)


def _stance_chart(sup, opp, neu, tw, S):
    """Horizontal stacked bar showing evidence stance breakdown."""
    total = sup + opp + neu or 1
    bar_w = tw * 0.6
    bar_h = 8*mm
    bar = Drawing(bar_w, bar_h)
    x = 0
    for count, col in [(sup, C_GREEN), (opp, C_RED), (neu, C_BLUE)]:
        w = bar_w * count / total
        bar.add(Rect(x, 0, w, bar_h, fillColor=col, strokeColor=None))
        if w > 8*mm:
            bar.add(String(x + w/2, bar_h/2 - 3, str(count),
                         fontName="Courier-Bold", fontSize=8,
                         fillColor=colors.white, textAnchor="middle"))
        x += w

    legend_row = [
        Paragraph(f'<font color="#{C_GREEN.hexval()[2:]}">[+]</font> Supporting ({sup})', S["body"]),
        Paragraph(f'<font color="#{C_RED.hexval()[2:]}">[-]</font> Opposing ({opp})', S["body"]),
        Paragraph(f'<font color="#{C_BLUE.hexval()[2:]}">[=]</font> Neutral ({neu})', S["body"]),
    ]
    return KeepTogether([bar, Spacer(1, 2*mm),
        Table([legend_row], colWidths=[tw/3]*3,
              style=[("LEFTPADDING", (0, 0), (-1, -1), 0)])])


def _reliability_drawing(score: int):
    """Draw 5 vector dots: filled for score, outlined for remainder. No font glyph issues."""
    score = max(0, min(5, score))
    w, h = 18*mm, 4*mm
    d = Drawing(w, h)
    r = 1.2*mm
    for i in range(5):
        cx = 2*mm + i * 3.0*mm
        cy = h / 2
        if i < score:
            d.add(Circle(cx, cy, r, fillColor=C_INK, strokeColor=None))
        else:
            d.add(Circle(cx, cy, r, fillColor=None, strokeColor=C_RULE, strokeWidth=0.7))
    return d


def _evidence_table(evidence, S, tw):
    header = [
        Paragraph("<b>Source</b>", S["body"]),
        Paragraph("<b>Stance</b>", S["body"]),
        Paragraph("<b>Rel.</b>", S["body"]),
        Paragraph("<b>Excerpt</b>", S["body"]),
    ]
    rows = [header]
    for e in evidence:
        stance = str(e.get("stance", ""))
        sc = C_GREEN if stance == "supporting" else C_RED if stance == "opposing" else C_BLUE
        try:
            rel = int(e.get("reliability", 3))
        except (TypeError, ValueError):
            rel = 3
        rows.append([
            Paragraph(f'<b>{_xml(e.get("source_name", ""))}</b><br/><font size="7">{_xml(e.get("date", ""))}</font>', S["body"]),
            Paragraph(f'<font color="#{sc.hexval()[2:]}"><b>{_xml(stance.upper())}</b></font>', S["body"]),
            _reliability_drawing(rel),
            Paragraph(_xml(str(e.get("excerpt", ""))[:180]), S["body"]),
        ])
    tbl = Table(rows, colWidths=[28*mm, 20*mm, 18*mm, tw-66*mm])
    tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), C_INK),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Courier-Bold"),
        ("FONTSIZE", (0, 0), (-1, 0), 7),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [C_PAPER, C_PAPER2]),
        ("BOX", (0, 0), (-1, -1), .5, C_RULE),
        ("GRID", (0, 0), (-1, -1), .3, C_RULE),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
    ]))
    return tbl


def _perspective_table(perspectives, S, tw):
    cols = len(perspectives) or 1
    col_w = tw / cols
    stance_cols = {"supporting": C_GREEN, "opposing": C_RED, "contextual": C_BLUE}
    cells = []
    for p in perspectives:
        stance = str(p.get("stance", ""))
        col = stance_cols.get(stance, C_FADED)
        items_html = "<br/>".join(
            f'* {_xml(item.get("text", ""))} <font color="#8a7a5a">[{_xml(item.get("who", ""))}]</font>'
            for item in (p.get("items") or []) if isinstance(item, dict)
        )
        cells.append([
            Paragraph(f'<font color="#{col.hexval()[2:]}"><b>{_xml(stance.upper())}</b></font>', S["eyebrow"]),
            Paragraph(items_html, S["body"]),
        ])
    tbl = Table([cells], colWidths=[col_w]*cols)
    tbl.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("BACKGROUND", (0, 0), (-1, -1), C_PAPER2),
        ("BOX", (0, 0), (-1, -1), .5, C_RULE),
        ("INNERGRID", (0, 0), (-1, -1), .3, C_RULE),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
    ]))
    return tbl


def _sticky_table(stickies, S, tw):
    """Render sticky notes as coloured table cells."""
    sliced = stickies[:4]
    col_w = tw / len(sliced)
    cells = []
    for s in sliced:
        cells.append(Paragraph(_xml(s.get("text", "")).replace("\n", "<br/>"), S["body"]))
    tbl = Table([cells], colWidths=[col_w]*len(cells))
    tbl.setStyle(TableStyle([
        ("BACKGROUND", (i, 0), (i, 0), _safe_hex_color(sliced[i].get("color", "#f5e96a")))
        for i in range(len(sliced))
    ] + [
        ("BOX", (0, 0), (-1, -1), .5, C_RULE),
        ("INNERGRID", (0, 0), (-1, -1), .3, C_RULE),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
    ]))
    return tbl


# ── helpers ───────────────────────────────────────────────────────────────────

def _sec(text, S):
    return Paragraph(f"- {_xml(text).upper()} -", S["section"])


def _box(text, style, label=""):
    tbl = Table([[Paragraph(text, style)]], colWidths=[TW])
    tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (0, 0), C_PAPER2),
        ("BOX", (0, 0), (0, 0), .5, C_RULE),
        ("LEFTPADDING", (0, 0), (0, 0), 8), ("RIGHTPADDING", (0, 0), (0, 0), 8),
        ("TOPPADDING", (0, 0), (0, 0), 6), ("BOTTOMPADDING", (0, 0), (0, 0), 6),
    ]))
    return tbl
