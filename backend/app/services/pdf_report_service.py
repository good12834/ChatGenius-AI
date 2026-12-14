import os
from datetime import datetime, timezone
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import (
    getSampleStyleSheet,
    ParagraphStyle
)
from reportlab.lib.units import mm
from reportlab.platypus import (
    SimpleDocTemplate,
    Paragraph,
    Spacer,
    Table,
    TableStyle,
    PageBreak
)

PAGE_WIDTH, PAGE_HEIGHT = A4
MARGIN = 18 * mm
CONTENT_WIDTH = PAGE_WIDTH - 2 * MARGIN

MAX_CELL_CHARS = 4000

ANALYSIS_LABELS = {
    "summary": "Document Summary",
    "classification": "Document Classification",
    "extraction": "Information Extraction",
    "comparison": "Document Comparison",
}


def safe_text(value):
    """Escape untrusted text before inserting it into ReportLab markup."""
    if value is None:
        return ""
    if isinstance(value, (dict, list)):
        value = str(value)

    text = escape(str(value)).replace("\n", "<br/>")
    if len(text) > MAX_CELL_CHARS:
        text = text[:MAX_CELL_CHARS] + "…"
    return text


def _styles():
    styles = getSampleStyleSheet()

    styles.add(ParagraphStyle(
        name="ReportTitle",
        parent=styles["Title"],
        fontName="Helvetica-Bold",
        fontSize=22,
        leading=28,
        alignment=TA_CENTER,
        spaceAfter=10,
    ))
    styles.add(ParagraphStyle(
        name="ReportSubtitle",
        parent=styles["Normal"],
        fontSize=11,
        textColor=colors.HexColor("#475569"),
        alignment=TA_CENTER,
        spaceAfter=4,
    ))
    styles.add(ParagraphStyle(
        name="SectionHeading",
        parent=styles["Heading1"],
        fontSize=15,
        leading=19,
        spaceBefore=16,
        spaceAfter=4,
        textColor=colors.HexColor("#1d4ed8"),
    ))
    styles.add(ParagraphStyle(
        name="SubHeading",
        parent=styles["Heading2"],
        fontSize=11.5,
        leading=15,
        spaceBefore=10,
        spaceAfter=5,
        textColor=colors.HexColor("#0f172a"),
    ))
    styles.add(ParagraphStyle(
        name="Meta",
        parent=styles["Normal"],
        fontSize=8.5,
        leading=11,
        textColor=colors.HexColor("#64748b"),
        spaceAfter=8,
    ))
    styles.add(ParagraphStyle(
        name="Body",
        parent=styles["Normal"],
        fontSize=9.5,
        leading=14,
        spaceAfter=4,
    ))
    styles.add(ParagraphStyle(
        name="Cell",
        parent=styles["Normal"],
        fontSize=8.5,
        leading=12,
    ))
    styles.add(ParagraphStyle(
        name="CellHeader",
        parent=styles["Normal"],
        fontName="Helvetica-Bold",
        fontSize=8.5,
        leading=12,
        textColor=colors.white,
    ))
    styles.add(ParagraphStyle(
        name="CellLabel",
        parent=styles["Normal"],
        fontName="Helvetica-Bold",
        fontSize=8.5,
        leading=12,
        textColor=colors.HexColor("#334155"),
    ))
    styles.add(ParagraphStyle(
        name="ReportBullet",
        parent=styles["Normal"],
        fontSize=9.5,
        leading=14,
        leftIndent=12,
        bulletIndent=2,
        spaceAfter=2,
    ))

    return styles


def add_section(story, title, styles):
    story.append(Spacer(1, 6))
    story.append(Paragraph(safe_text(title), styles["SectionHeading"]))


def _add_subheading(story, title, styles):
    story.append(Paragraph(safe_text(title), styles["SubHeading"]))


def _table(data, col_widths, styles, header=True):
    table = Table(data, colWidths=col_widths, repeatRows=1 if header else 0)
    commands = [
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#cbd5e1")),
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 5),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]

    if header:
        commands.append((
            "BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1d4ed8")
        ))
        commands.append((
            "ROWBACKGROUNDS", (0, 1), (-1, -1),
            [colors.white, colors.HexColor("#f1f5f9")]
        ))
    else:
        commands.append((
            "ROWBACKGROUNDS", (0, 0), (-1, -1),
            [colors.white, colors.HexColor("#f1f5f9")]
        ))

    table.setStyle(TableStyle(commands))
    return table


def _kv_table(rows, styles):
    data = [
        [
            Paragraph(safe_text(label), styles["CellLabel"]),
            Paragraph(safe_text(value), styles["Cell"]),
        ]
        for label, value in rows
    ]

    if not data:
        return None

    return _table(data, [38 * mm, CONTENT_WIDTH - 38 * mm], styles, header=False)


def _record_table(items, fields, styles):
    """Render a list of dictionaries as a table with the given fields."""
    if not items:
        return None

    header = [
        Paragraph(safe_text(label), styles["CellHeader"])
        for _, label in fields
    ]
    data = [header]

    for item in items:
        if not isinstance(item, dict):
            continue

        data.append([
            Paragraph(safe_text(item.get(key)), styles["Cell"])
            for key, _ in fields
        ])

    if len(data) == 1:
        return None

    width = CONTENT_WIDTH / len(fields)
    return _table(data, [width] * len(fields), styles)


def _add_bullets(story, items, styles):
    added = False

    for item in items or []:
        if isinstance(item, dict):
            text = item.get("details") or item.get("text") or ""
        else:
            text = item

        if not str(text).strip():
            continue

        story.append(Paragraph(safe_text(text), styles["ReportBullet"], bulletText="•"))
        added = True

    if not added:
        story.append(Paragraph("No information identified.", styles["Body"]))


def _analysis_meta(analysis):
    parts = []
    if analysis.get("document_name"):
        parts.append(f"Document: {analysis['document_name']}")
    if analysis.get("model_name"):
        parts.append(f"Model: {analysis['model_name']}")
    if analysis.get("created_at"):
        parts.append(f"Created: {analysis['created_at']}")
    return " · ".join(parts)


def _render_summary(story, result, styles):
    _add_subheading(story, "Executive summary", styles)
    story.append(Paragraph(
        safe_text(result.get("summary")) or "No summary available.",
        styles["Body"]
    ))

    if result.get("summary_type"):
        story.append(Paragraph(
            safe_text(f"Summary type: {result['summary_type']}"),
            styles["Meta"]
        ))

    _add_subheading(story, "Key points", styles)
    _add_bullets(story, result.get("key_points"), styles)

    _add_subheading(story, "Important dates", styles)
    table = _record_table(
        result.get("important_dates"),
        [("date", "Date"), ("description", "Description")],
        styles
    )
    if table:
        story.append(table)
    else:
        story.append(Paragraph("No important dates identified.", styles["Body"]))

    _add_subheading(story, "Action items", styles)
    table = _record_table(
        result.get("action_items"),
        [
            ("task", "Task"),
            ("responsible_person", "Responsible"),
            ("deadline", "Deadline"),
        ],
        styles
    )
    if table:
        story.append(table)
    else:
        story.append(Paragraph("No action items identified.", styles["Body"]))


def _render_classification(story, result, styles):
    rows = [
        ("Document type", result.get("document_type")),
        ("Category", result.get("category")),
        ("Description", result.get("description")),
        ("Language", result.get("language")),
        ("Confidence", result.get("confidence")),
        ("Tags", ", ".join(result.get("tags") or [])),
        ("Keywords", ", ".join(result.get("keywords") or [])),
    ]
    story.append(_kv_table(rows, styles))


def _render_extraction(story, result, styles):
    sections = [
        (
            "People",
            result.get("people"),
            [("name", "Name"), ("role", "Role"), ("evidence", "Evidence")],
        ),
        (
            "Organizations",
            result.get("organizations"),
            [("name", "Name"), ("type", "Type"), ("evidence", "Evidence")],
        ),
        (
            "Important dates",
            result.get("dates"),
            [
                ("date", "Date"),
                ("description", "Description"),
                ("type", "Type"),
            ],
        ),
        (
            "Amounts",
            result.get("amounts"),
            [
                ("value", "Amount"),
                ("currency", "Currency"),
                ("description", "Description"),
            ],
        ),
        (
            "Contact information",
            result.get("contacts"),
            [("type", "Type"), ("value", "Value"), ("owner", "Owner")],
        ),
        (
            "Important facts",
            result.get("facts"),
            [("fact", "Fact"), ("evidence", "Evidence")],
        ),
    ]

    for title, items, fields in sections:
        _add_subheading(story, title, styles)
        table = _record_table(items, fields, styles)
        if table:
            story.append(table)
        else:
            story.append(Paragraph("No information found.", styles["Body"]))


def _render_comparison(story, result, styles):
    _add_subheading(story, "Overview", styles)
    story.append(Paragraph(
        safe_text(result.get("overview")) or "No overview available.",
        styles["Body"]
    ))

    _add_subheading(story, "Compared documents", styles)
    _add_bullets(
        story,
        [
            f"{item.get('name')} (ID {item.get('id')})"
            for item in result.get("compared_documents") or []
            if isinstance(item, dict)
        ],
        styles
    )

    _add_subheading(story, "Similarities", styles)
    table = _record_table(
        result.get("similarities"),
        [("topic", "Topic"), ("details", "Details")],
        styles
    )
    if table:
        story.append(table)
    else:
        story.append(Paragraph("No similarities identified.", styles["Body"]))

    _add_subheading(story, "Differences", styles)
    differences = result.get("differences") or []
    if not differences:
        story.append(Paragraph("No differences identified.", styles["Body"]))

    for item in differences:
        if not isinstance(item, dict):
            continue

        story.append(Paragraph(
            f"{safe_text(item.get('topic'))} "
            f"<font size='8' color='#64748b'>"
            f"({safe_text(item.get('importance') or 'unknown')} importance)"
            f"</font>",
            styles["Body"]
        ))
        story.append(Paragraph(
            safe_text(item.get("details")),
            styles["Body"]
        ))

        values = item.get("values") or []
        if values:
            data = [[
                Paragraph("Document", styles["CellHeader"]),
                Paragraph("Value", styles["CellHeader"]),
            ]]
            for value in values:
                if not isinstance(value, dict):
                    continue
                data.append([
                    Paragraph(
                        safe_text(value.get("document_name")),
                        styles["Cell"]
                    ),
                    Paragraph(safe_text(value.get("value")), styles["Cell"]),
                ])

            if len(data) > 1:
                story.append(_table(
                    data,
                    [60 * mm, CONTENT_WIDTH - 60 * mm],
                    styles
                ))

        story.append(Spacer(1, 3))

    _add_subheading(story, "Conflicts", styles)
    table = _record_table(
        result.get("conflicts"),
        [("topic", "Topic"), ("details", "Details")],
        styles
    )
    if table:
        story.append(table)
    else:
        story.append(Paragraph("No conflicts identified.", styles["Body"]))

    _add_subheading(story, "Missing information", styles)
    table = _record_table(
        result.get("missing_information"),
        [("topic", "Topic"), ("details", "Details")],
        styles
    )
    if table:
        story.append(table)
    else:
        story.append(Paragraph(
            "No missing information identified.",
            styles["Body"]
        ))

    _add_subheading(story, "Recommendations", styles)
    _add_bullets(story, result.get("recommendations"), styles)


def _render_generic(story, result, styles):
    story.append(Paragraph(
        safe_text(result) if result else "No result data available.",
        styles["Body"]
    ))


RENDERERS = {
    "summary": _render_summary,
    "classification": _render_classification,
    "extraction": _render_extraction,
    "comparison": _render_comparison,
}


def _footer(canvas, doc):
    canvas.saveState()
    canvas.setFont("Helvetica", 8)
    canvas.setFillColor(colors.HexColor("#94a3b8"))
    canvas.drawString(
        MARGIN,
        12 * mm,
        "ChatGenius AI · Document Intelligence Report"
    )
    canvas.drawRightString(
        PAGE_WIDTH - MARGIN,
        12 * mm,
        f"Page {doc.page}"
    )
    canvas.restoreState()


def build_pdf_report(title, analyses, output_path, generated_at=None):
    """Write a PDF report for the given analyses to output_path."""
    if not analyses:
        raise ValueError("At least one analysis is required.")

    generated_at = generated_at or datetime.now(timezone.utc)
    folder = os.path.dirname(output_path)
    if folder:
        os.makedirs(folder, exist_ok=True)

    styles = _styles()
    story = [
        Spacer(1, 40 * mm),
        Paragraph(safe_text(title), styles["ReportTitle"]),
        Paragraph(
            "Document Intelligence Report", styles["ReportSubtitle"]
        ),
        Paragraph(
            "Generated by ChatGenius AI on "
            f"{generated_at.strftime('%d %B %Y, %H:%M')} UTC",
            styles["ReportSubtitle"]
        ),
        Spacer(1, 14 * mm),
    ]

    contents = [[
        Paragraph("#", styles["CellHeader"]),
        Paragraph("Analysis", styles["CellHeader"]),
        Paragraph("Document", styles["CellHeader"]),
        Paragraph("Model", styles["CellHeader"]),
    ]]

    for index, analysis in enumerate(analyses, start=1):
        contents.append([
            Paragraph(str(index), styles["Cell"]),
            Paragraph(
                safe_text(
                    ANALYSIS_LABELS.get(
                        analysis.get("analysis_type"),
                        analysis.get("analysis_type") or "Analysis"
                    )
                ),
                styles["Cell"]
            ),
            Paragraph(safe_text(analysis.get("document_name")), styles["Cell"]),
            Paragraph(safe_text(analysis.get("model_name")), styles["Cell"]),
        ])

    story.append(Paragraph("Contents", styles["SubHeading"]))
    story.append(_table(
        contents,
        [8 * mm, 52 * mm, 74 * mm, CONTENT_WIDTH - 134 * mm],
        styles
    ))
    story.append(PageBreak())

    for index, analysis in enumerate(analyses, start=1):
        analysis_type = analysis.get("analysis_type") or "analysis"
        label = ANALYSIS_LABELS.get(analysis_type, analysis_type.title())

        add_section(story, f"{index}. {label}", styles)

        meta = _analysis_meta(analysis)
        if meta:
            story.append(Paragraph(safe_text(meta), styles["Meta"]))

        result = analysis.get("result")
        if not isinstance(result, dict):
            result = {"value": result}

        renderer = RENDERERS.get(analysis_type, _render_generic)
        renderer(story, result, styles)

        if index != len(analyses):
            story.append(PageBreak())

    doc = SimpleDocTemplate(
        output_path,
        pagesize=A4,
        leftMargin=MARGIN,
        rightMargin=MARGIN,
        topMargin=MARGIN,
        bottomMargin=20 * mm,
        title=title,
        author="ChatGenius AI",
    )
    doc.build(story, onFirstPage=_footer, onLaterPages=_footer)

    return output_path
