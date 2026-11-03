"""
pdf_export.py  v2
==================
Full case file PDF — includes images, credibility graphs,
evidence charts, all sections. Matches the UI visually.

Install: pip install reportlab Pillow requests
"""

import io, requests
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.lib import colors
from reportlab.platypus import (
    SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle,
    HRFlowable, KeepTogether, Image as RLImage
)
from reportlab.lib.enums import TA_LEFT, TA_CENTER, TA_RIGHT
from reportlab.pdfgen import canvas as rl_canvas
from reportlab.graphics.shapes import Drawing, Rect, String, Circle, Line
from reportlab.graphics import renderPDF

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


# ══════════════════════════════════════════════════════════════════════════════
#  ENTRY POINT
# ══════════════════════════════════════════════════════════════════════════════

def export_pdf(case_dict: dict) -> bytes:
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf, pagesize=A4,
        leftMargin=ML, rightMargin=MR, topMargin=MT, bottomMargin=MB,
        title=f"Vimarzana Centrum — {case_dict.get('case_id','')}",
        author="Vimarzana Centrum — Investigative Intelligence",
    )
    S = _styles()
    try:
        story = _build(case_dict, S)
        doc.build(
            story,
            onFirstPage  = lambda c,d: _page_template(c, d, case_dict),
            onLaterPages = lambda c,d: _page_template(c, d, case_dict),
        )
    except Exception as e:
        import traceback
        traceback.print_exc()
        buf = io.BytesIO()
        doc_err = SimpleDocTemplate(
            buf, pagesize=A4,
            leftMargin=ML, rightMargin=MR, topMargin=MT, bottomMargin=MB,
            title=f"Vimarzana Centrum — {case_dict.get('case_id','')}",
            author="Vimarzana Centrum — Investigative Intelligence",
        )
        story_err = [
            Paragraph("VIMARZANA CENTRUM — PDF EXPORT ERROR", S["eyebrow"]),
            Paragraph(case_dict.get("case_id",""), S["case_id"]),
            Paragraph(f"An error occurred building the full PDF: {e}", S["body"]),
            Paragraph("Please try again or contact support.", S["body"]),
        ]
        doc_err.build(
            story_err,
            onFirstPage  = lambda c,d: _page_template(c, d, case_dict),
            onLaterPages = lambda c,d: _page_template(c, d, case_dict),
        )
    return buf.getvalue()


# ── page template ─────────────────────────────────────────────────────────────

def _page_template(c, doc, d):
    c.saveState()
    # left margin red line
    c.setStrokeColor(C_RULE); c.setLineWidth(0.5)
    c.line(ML-4*mm, H-MT, ML-4*mm, MB)
    # top rule
    c.setStrokeColor(C_INK); c.setLineWidth(1)
    c.line(ML, H-MT+5*mm, W-MR, H-MT+5*mm)
    # header
    c.setFont("Courier", 7); c.setFillColor(C_FADED)
    c.drawString(ML, H-MT+7*mm, "VIMARZANA CENTRUM — CASE FILE")
    c.drawRightString(W-MR, H-MT+7*mm, d.get("case_id",""))
    # footer
    c.setStrokeColor(C_RULE); c.setLineWidth(0.5)
    c.line(ML, MB-5*mm, W-MR, MB-5*mm)
    c.setFont("Courier", 7); c.setFillColor(C_FADED)
    c.drawString(ML, MB-9*mm, "AI Investigative Unit — Auto-generated report")
    c.drawRightString(W-MR, MB-9*mm, f"Page {doc.page}  |  {d.get('created_at','')}")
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
    story.append(Paragraph("VIMARZANA CENTRUM — CASE FILE", S["eyebrow"]))
    story.append(Paragraph(d.get("case_id",""), S["case_id"]))
    story.append(Paragraph(
        f"Opened: {d.get('created_at','')}  |  Category: {d.get('category','')}  |  Source: {d.get('source_type','')}",
        S["eyebrow"]
    ))
    story.append(sp(2))

    # stamp row
    stamps = [(d.get("category",""), C_RED), (d.get("source_type","").upper(), C_BLUE), (d.get("status","open").upper(), C_GREEN)]
    stamp_tbl = Table(
        [[Paragraph(f'<font color="white"><b>{s}</b></font>', S["eyebrow"]) for s,_ in stamps]],
        colWidths=[TW/3]*3
    )
    stamp_tbl.setStyle(TableStyle(
        [("BACKGROUND",(i,0),(i,0),col) for i,(s,col) in enumerate(stamps)] +
        [("ALIGN",(0,0),(-1,-1),"CENTER"),("VALIGN",(0,0),(-1,-1),"MIDDLE"),
         ("TOPPADDING",(0,0),(-1,-1),4),("BOTTOMPADDING",(0,0),(-1,-1),4)]
    ))
    story.append(stamp_tbl)
    story.append(sp(3))
    story.append(hr(C_INK, 1))

    # ── SUBJECT ──────────────────────────────────────────────────────────────
    story.append(_sec("Subject of investigation", S))
    story.append(Paragraph(d.get("subject",""), S["subject"]))
    story.append(_box(d.get("source_summary",""), S["body"], "FIELD NOTES"))
    story.append(sp(3))

    # ── CREDIBILITY WITH VISUAL RING + BARS ──────────────────────────────────
    story.append(hr())
    story.append(_sec("Credibility assessment", S))
    cred = d.get("credibility", {})
    story.append(_credibility_block(cred, S, TW))
    story.append(sp(2))

    # consensus strip visual
    story.append(_consensus_strip(cred, TW, S))
    story.append(sp(3))

    # ── EXHIBIT IMAGES ───────────────────────────────────────────────────────
    photos = [p for p in d.get("photos",[]) if p.get("image_url")]
    if photos:
        story.append(hr())
        story.append(_sec("Exhibits", S))
        story.append(_photo_grid(photos, S, TW))
        story.append(sp(3))

    # ── CLAIMS ───────────────────────────────────────────────────────────────
    claims = d.get("claims",[])
    if claims:
        story.append(hr())
        story.append(_sec(f"Extracted claims ({len(claims)})", S))
        for i, c in enumerate(claims):
            col = C_RED if c.get("type") in ("statistical","causal") else C_BLUE if c.get("type")=="entity" else C_FADED
            block = [
                Paragraph(f'<font color="#{col.hexval()[2:]}" size="7"><b>CLAIM {str(i+1).zfill(3)}</b>  {c.get("type","").upper()}  Priority {c.get("priority",0)}/10</font>', S["eyebrow"]),
                Paragraph(c.get("text",""), S["body_bold"]),
            ]
            if c.get("original_excerpt"):
                block.append(Paragraph(f'"{c["original_excerpt"]}"', S["italic"]))
            if c.get("entities"):
                block.append(Paragraph(f'Entities: {", ".join(c["entities"])}', S["eyebrow"]))
            story.append(KeepTogether(block + [sp(2)]))

    # ── EVIDENCE TABLE + STANCE CHART ────────────────────────────────────────
    evidence = d.get("evidence",[])
    if evidence:
        story.append(hr())
        story.append(_sec(f"Evidence ({len(evidence)} sources)", S))
        # stance pie chart
        sup = sum(1 for e in evidence if e.get("stance")=="supporting")
        opp = sum(1 for e in evidence if e.get("stance")=="opposing")
        neu = sum(1 for e in evidence if e.get("stance")=="neutral")
        story.append(_stance_chart(sup, opp, neu, TW, S))
        story.append(sp(2))
        # evidence table
        story.append(_evidence_table(evidence, S, TW))
        story.append(sp(3))

    # ── CONTRADICTIONS ────────────────────────────────────────────────────────
    contradictions = d.get("contradictions",[])
    if contradictions:
        story.append(hr())
        story.append(_sec("Contradictions detected", S))
        for con in contradictions:
            story.append(KeepTogether([
                Paragraph(f'<font color="#{C_RED.hexval()[2:]}">! {con.get("label","")}</font>', S["body_bold"]),
                Table([[
                    Paragraph(f'<b>{con.get("source_a_label","")}</b><br/>{con.get("source_a_text","")}', S["body"]),
                    Paragraph(f'<b>{con.get("source_b_label","")}</b><br/>{con.get("source_b_text","")}', S["body"]),
                ]], colWidths=[TW/2-2*mm, TW/2-2*mm],
                style=[("BACKGROUND",(0,0),(-1,-1),C_PAPER2),("BOX",(0,0),(-1,-1),.5,C_RULE),
                       ("VALIGN",(0,0),(-1,-1),"TOP"),("TOPPADDING",(0,0),(-1,-1),5),
                       ("BOTTOMPADDING",(0,0),(-1,-1),5),("LEFTPADDING",(0,0),(-1,-1),5)]),
                sp(2),
            ]))

    # ── PERSPECTIVE MAP ───────────────────────────────────────────────────────
    perspectives = d.get("perspectives",[])
    if perspectives:
        story.append(hr())
        story.append(_sec("Perspective map", S))
        story.append(_perspective_table(perspectives, S, TW))
        story.append(sp(3))

    # ── CONSENSUS ────────────────────────────────────────────────────────────
    if d.get("consensus_summary"):
        story.append(hr())
        story.append(_sec("Consensus analysis", S))
        story.append(_box(d["consensus_summary"], S["body"], "CONSENSUS"))
        story.append(sp(3))

    # ── FOLLOW-UP ────────────────────────────────────────────────────────────
    questions = d.get("follow_up_questions",[])
    if questions:
        story.append(hr())
        story.append(_sec("Further lines of inquiry", S))
        for q in questions:
            story.append(Paragraph(f'<b>{q.get("number","")} —</b> {q.get("text","")}', S["body"]))
            story.append(sp(1))
        story.append(sp(2))

    # ── STICKY NOTES SUMMARY ─────────────────────────────────────────────────
    stickies = d.get("sticky_notes",[])
    if stickies:
        story.append(hr())
        story.append(_sec("Investigator notes", S))
        story.append(_sticky_table(stickies, S, TW))
        story.append(sp(3))

    # ── SIGNATURE ────────────────────────────────────────────────────────────
    story.append(hr(C_INK, 1))
    story.append(sp(2))
    story.append(Paragraph("Vimarzana Centrum", S["sig"]))
    story.append(Paragraph(f"AI Investigative Unit — {d.get('case_id','')} — {d.get('created_at','')}", S["sig_sub"]))

    return story


# ══════════════════════════════════════════════════════════════════════════════
#  VISUAL COMPONENTS
# ══════════════════════════════════════════════════════════════════════════════

def _credibility_block(cred, S, tw):
    score = cred.get("score", 0)
    score_col = C_GREEN if score >= 65 else C_AMBER if score >= 40 else C_RED

    # left: score ring drawn with ReportLab shapes
    ring_d = _score_ring(score, score_col)

    # right: verdict + bars
    dims = [
        ("Source quality",         cred.get("source_quality",0)),
        ("Cross-source consensus", cred.get("cross_source_consensus",0)),
        ("Methodological rigour",  cred.get("methodological_rigour",0)),
        ("Claim precision",        cred.get("claim_precision",0)),
    ]
    bar_rows = []
    for label, val in dims:
        bc = C_GREEN if val>=65 else C_AMBER if val>=40 else C_RED
        bar_rows.append([
            Paragraph(label, S["body"]),
            _bar_drawing(val, bc, tw=tw*0.42),
            Paragraph(f"{val}%", S["body"]),
        ])

    right_content = [
        Paragraph(cred.get("verdict",""), S["verdict"]),
        Spacer(1, 2*mm),
        Paragraph(cred.get("reasoning",""), S["reasoning"]),
        Spacer(1, 3*mm),
        Table(bar_rows, colWidths=[38*mm, tw*0.42, 14*mm],
              style=[("VALIGN",(0,0),(-1,-1),"MIDDLE"),
                     ("TOPPADDING",(0,0),(-1,-1),2),
                     ("BOTTOMPADDING",(0,0),(-1,-1),2),
                     ("LEFTPADDING",(0,0),(-1,-1),0)]),
    ]

    tbl = Table([[ring_d, right_content]], colWidths=[36*mm, tw-36*mm])
    tbl.setStyle(TableStyle([
        ("VALIGN",(0,0),(-1,-1),"TOP"),
        ("BACKGROUND",(0,0),(-1,-1),C_PAPER2),
        ("BOX",(0,0),(-1,-1),.5,C_RULE),
        ("LEFTPADDING",(0,0),(-1,-1),6),
        ("RIGHTPADDING",(0,0),(-1,-1),6),
        ("TOPPADDING",(0,0),(-1,-1),6),
        ("BOTTOMPADDING",(0,0),(-1,-1),6),
    ]))
    return tbl


def _score_ring(score, col):
    """Draw credibility score as a ring using ReportLab Drawing."""
    size = 30*mm
    d = Drawing(size, size)
    cx, cy, r = size/2, size/2, size/2-3
    import math
    # background ring
    d.add(Circle(cx, cy, r, fillColor=None, strokeColor=C_RULE, strokeWidth=4))
    # score arc (approximate with line segments)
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
    # score text
    d.add(String(cx, cy-3, str(score),
                 fontName="Courier-Bold", fontSize=14,
                 fillColor=col, textAnchor="middle"))
    return d


def _bar_drawing(val, col, tw=60*mm, h=3*mm):
    """Horizontal progress bar as a Drawing."""
    d = Drawing(tw, h)
    # background
    d.add(Rect(0, 0, tw, h, fillColor=C_RULE, strokeColor=None))
    # fill
    if val > 0:
        d.add(Rect(0, 0, tw*val/100, h, fillColor=col, strokeColor=None))
    return d


def _consensus_strip(cred, tw, S):
    sup = cred.get("supporting_pct", 33)
    opp = cred.get("opposing_pct", 34)
    neu = cred.get("neutral_pct", 33)
    h = 5*mm
    d = Drawing(tw, h)
    x = 0
    for pct, col in [(sup, C_GREEN), (opp, C_RED), (neu, C_BLUE)]:
        w = tw * pct / 100
        d.add(Rect(x, 0, w, h, fillColor=col, strokeColor=None))
        x += w

    legend = Table([[
        Paragraph(f'<font color="#{C_GREEN.hexval()[2:]}">■</font> Supporting {sup}%', S["eyebrow"]),
        Paragraph(f'<font color="#{C_RED.hexval()[2:]}">■</font> Opposing {opp}%', S["eyebrow"]),
        Paragraph(f'<font color="#{C_BLUE.hexval()[2:]}">■</font> Neutral {neu}%', S["eyebrow"]),
    ]], colWidths=[tw/3]*3)

    return KeepTogether([d, Spacer(1,2*mm), legend])


def _photo_grid(photos, S, tw):
    """Render exhibit photos in a 2-column grid."""
    cols = 2
    col_w = (tw - 6*mm) / cols
    img_h = 45*mm

    rows = []
    row = []
    for i, p in enumerate(photos[:4]):
        img = _fetch_image(p.get("image_url",""), col_w, img_h)
        cell = [
            img,
            Paragraph(f'<b>{p.get("exhibit","")}</b>', S["caption"]),
            Paragraph(p.get("label",""), S["caption"]),
        ]
        row.append(cell)
        if len(row) == cols or i == len(photos)-1:
            while len(row) < cols:
                row.append([Paragraph("", S["caption"])])
            rows.append(row)
            row = []

    if not rows:
        return Spacer(1, 1*mm)

    tbl = Table(rows, colWidths=[col_w]*cols)
    tbl.setStyle(TableStyle([
        ("VALIGN",(0,0),(-1,-1),"TOP"),
        ("ALIGN",(0,0),(-1,-1),"CENTER"),
        ("BOX",(0,0),(-1,-1),.5,C_RULE),
        ("INNERGRID",(0,0),(-1,-1),.3,C_RULE),
        ("TOPPADDING",(0,0),(-1,-1),4),
        ("BOTTOMPADDING",(0,0),(-1,-1),4),
        ("LEFTPADDING",(0,0),(-1,-1),4),
        ("BACKGROUND",(0,0),(-1,-1),C_PAPER2),
    ]))
    return tbl


def _fetch_image(url, max_w, max_h):
    """Download and return a ReportLab Image, or a placeholder on failure."""
    try:
        if not url or url == "#":
            raise ValueError("no url")
        resp = requests.get(url, timeout=5, stream=True)  # 5s max per image
        resp.raise_for_status()
        # cap download at 8MB to avoid bloating the PDF or OOMing
        chunks = []
        total = 0
        for chunk in resp.iter_content(chunk_size=65536):
            total += len(chunk)
            if total > 8 * 1024 * 1024:
                raise ValueError("image too large (>8MB)")
            chunks.append(chunk)
        buf = io.BytesIO(b"".join(chunks))
        img = RLImage(buf, width=max_w-8*mm, height=max_h)
        img.hAlign = "CENTER"
        return img
    except Exception:
        # placeholder box — never crash the PDF over a missing image
        d = Drawing(max_w-8*mm, max_h)
        d.add(Rect(0, 0, max_w-8*mm, max_h, fillColor=C_PAPER2, strokeColor=C_RULE, strokeWidth=.5))
        d.add(String((max_w-8*mm)/2, max_h/2, "[ image ]",
                      fontName="Courier", fontSize=8, fillColor=C_FADED, textAnchor="middle"))
        return d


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
        Paragraph(f'<font color="#{C_GREEN.hexval()[2:]}">■</font> Supporting ({sup})', S["body"]),
        Paragraph(f'<font color="#{C_RED.hexval()[2:]}">■</font> Opposing ({opp})', S["body"]),
        Paragraph(f'<font color="#{C_BLUE.hexval()[2:]}">■</font> Neutral ({neu})', S["body"]),
    ]
    return KeepTogether([bar, Spacer(1, 2*mm),
        Table([legend_row], colWidths=[tw/3]*3,
              style=[("LEFTPADDING",(0,0),(-1,-1),0)])])


def _evidence_table(evidence, S, tw):
    header = [
        Paragraph("<b>Source</b>", S["body"]),
        Paragraph("<b>Stance</b>", S["body"]),
        Paragraph("<b>Rel.</b>", S["body"]),
        Paragraph("<b>Excerpt</b>", S["body"]),
    ]
    rows = [header]
    for e in evidence:
        sc = C_GREEN if e.get("stance")=="supporting" else C_RED if e.get("stance")=="opposing" else C_BLUE
        rows.append([
            Paragraph(f'<b>{e.get("source_name","")}</b><br/><font size="7">{e.get("date","")}</font>', S["body"]),
            Paragraph(f'<font color="#{sc.hexval()[2:]}">{e.get("stance","").upper()}</font>', S["body"]),
            Paragraph("●"*e.get("reliability",0)+"○"*(5-e.get("reliability",0)), S["body"]),
            Paragraph(e.get("excerpt","")[:180], S["body"]),
        ])
    tbl = Table(rows, colWidths=[28*mm, 20*mm, 16*mm, tw-66*mm])
    tbl.setStyle(TableStyle([
        ("BACKGROUND",(0,0),(-1,0),C_INK),
        ("TEXTCOLOR",(0,0),(-1,0),colors.white),
        ("FONTNAME",(0,0),(-1,0),"Courier-Bold"),
        ("FONTSIZE",(0,0),(-1,0),7),
        ("ROWBACKGROUNDS",(0,1),(-1,-1),[C_PAPER, C_PAPER2]),
        ("BOX",(0,0),(-1,-1),.5,C_RULE),
        ("GRID",(0,0),(-1,-1),.3,C_RULE),
        ("VALIGN",(0,0),(-1,-1),"TOP"),
        ("TOPPADDING",(0,0),(-1,-1),4),
        ("BOTTOMPADDING",(0,0),(-1,-1),4),
        ("LEFTPADDING",(0,0),(-1,-1),4),
    ]))
    return tbl


def _perspective_table(perspectives, S, tw):
    cols = len(perspectives) or 1
    col_w = tw / cols
    stance_cols = {"supporting": C_GREEN, "opposing": C_RED, "contextual": C_BLUE}
    cells = []
    for p in perspectives:
        stance = p.get("stance","")
        col = stance_cols.get(stance, C_FADED)
        items_text = "\n".join(
            f"• {item.get('text','')}  [{item.get('who','')}]"
            for item in p.get("items",[])
        )
        cells.append([
            Paragraph(f'<font color="#{col.hexval()[2:]}"><b>{stance.upper()}</b></font>', S["eyebrow"]),
            Paragraph(items_text, S["body"]),
        ])
    tbl = Table([cells], colWidths=[col_w]*cols)
    tbl.setStyle(TableStyle([
        ("VALIGN",(0,0),(-1,-1),"TOP"),
        ("BACKGROUND",(0,0),(-1,-1),C_PAPER2),
        ("BOX",(0,0),(-1,-1),.5,C_RULE),
        ("INNERGRID",(0,0),(-1,-1),.3,C_RULE),
        ("TOPPADDING",(0,0),(-1,-1),5),
        ("BOTTOMPADDING",(0,0),(-1,-1),5),
        ("LEFTPADDING",(0,0),(-1,-1),5),
    ]))
    return tbl


def _sticky_table(stickies, S, tw):
    """Render sticky notes as coloured table cells."""
    col_w = tw / min(len(stickies), 4)
    cells = []
    for s in stickies[:4]:
        bg = colors.HexColor(s.get("color","#f5e96a"))
        cells.append(Paragraph(s.get("text","").replace("\n","<br/>"), S["body"]))
    tbl = Table([cells], colWidths=[col_w]*len(cells))
    tbl.setStyle(TableStyle([
        ("BACKGROUND",(i,0),(i,0), colors.HexColor(stickies[i].get("color","#f5e96a")))
        for i in range(len(stickies[:4]))
    ] + [
        ("BOX",(0,0),(-1,-1),.5,C_RULE),
        ("INNERGRID",(0,0),(-1,-1),.3,C_RULE),
        ("VALIGN",(0,0),(-1,-1),"TOP"),
        ("TOPPADDING",(0,0),(-1,-1),6),
        ("BOTTOMPADDING",(0,0),(-1,-1),6),
        ("LEFTPADDING",(0,0),(-1,-1),5),
    ]))
    return tbl


# ── helpers ───────────────────────────────────────────────────────────────────

def _sec(text, S):
    return Paragraph(f"— {text.upper()} —", S["section"])

def _box(text, style, label=""):
    tbl = Table([[Paragraph(text, style)]], colWidths=[TW])
    tbl.setStyle(TableStyle([
        ("BACKGROUND",(0,0),(0,0),C_PAPER2),
        ("BOX",(0,0),(0,0),.5,C_RULE),
        ("LEFTPADDING",(0,0),(0,0),8),("RIGHTPADDING",(0,0),(0,0),8),
        ("TOPPADDING",(0,0),(0,0),6),("BOTTOMPADDING",(0,0),(0,0),6),
    ]))
    return tbl
