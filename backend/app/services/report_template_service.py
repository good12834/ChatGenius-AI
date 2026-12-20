"""Layout and styling for general-purpose PDF reports.

Renders a :class:`~app.services.document_generation_service.ReportDocument`
into reportlab flowables: styled headings, paragraphs, tables, native bar
charts, citation lists, page headers and numbered footers.

This is separate from the analytics ``pdf_report_service`` (which stays
dedicated to document-intelligence reports); only the reportlab dependency is
shared.
"""

from __future__ import annotations

from typing import Any, Dict, List
from xml.sax.saxutils import escape

from reportlab.graphics.shapes import Drawing, Rect, String
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (
    KeepTogether,
    Paragraph,
    Spacer,
    Table,
    TableStyle,
)

PRIMARY = colors.HexColor("#6d28d9")
ACCENT = colors.HexColor("#3b82f6")
MUTED = colors.HexColor("#6b7280")
BORDER = colors.HexColor("#d1d5db")
HEADER_BG = colors.HexColor("#ede9fe")

MAX_TABLE_ROWS = 40
MAX_TABLE_COLUMNS = 6
MAX_CHART_ITEMS = 12


class ReportTemplateService:
    PAGE_SIZE = A4
    MARGIN_LEFT = 18 * mm
    MARGIN_RIGHT = 18 * mm
    MARGIN_TOP = 22 * mm
    MARGIN_BOTTOM = 20 * mm

    @classmethod
    def styles(cls) -> Dict[str, ParagraphStyle]:
        base = getSampleStyleSheet()
        return {
            "title": ParagraphStyle(
                "ReportTitle",
                parent=base["Title"],
                fontName="Helvetica-Bold",
                fontSize=21,
                leading=26,
                textColor=PRIMARY,
                alignment=0,
                spaceAfter=4,
            ),
            "subtitle": ParagraphStyle(
                "ReportSubtitle",
                parent=base["Normal"],
                fontName="Helvetica",
                fontSize=9.5,
                leading=13,
                textColor=MUTED,
                spaceAfter=12,
            ),
            "h1": ParagraphStyle(
                "ReportH1",
                parent=base["Heading1"],
                fontName="Helvetica-Bold",
                fontSize=14,
                leading=18,
                textColor=colors.HexColor("#111827"),
                spaceBefore=12,
                spaceAfter=6,
            ),
            "h2": ParagraphStyle(
                "ReportH2",
                parent=base["Heading2"],
                fontName="Helvetica-Bold",
                fontSize=11,
                leading=15,
                textColor=colors.HexColor("#374151"),
                spaceBefore=8,
                spaceAfter=4,
            ),
            "body": ParagraphStyle(
                "ReportBody",
                parent=base["BodyText"],
                fontName="Helvetica",
                fontSize=9.5,
                leading=14,
                textColor=colors.HexColor("#1f2937"),
                spaceAfter=6,
            ),
            "bullet": ParagraphStyle(
                "ReportBullet",
                parent=base["BodyText"],
                fontName="Helvetica",
                fontSize=9,
                leading=13,
                leftIndent=12,
                bulletIndent=3,
                textColor=colors.HexColor("#1f2937"),
            ),
            "small": ParagraphStyle(
                "ReportSmall",
                parent=base["BodyText"],
                fontName="Helvetica",
                fontSize=8,
                leading=11,
                textColor=MUTED,
            ),
            "table_header": ParagraphStyle(
                "TableHeader",
                parent=base["BodyText"],
                fontName="Helvetica-Bold",
                fontSize=8,
                leading=10,
                textColor=colors.HexColor("#111827"),
            ),
            "table_cell": ParagraphStyle(
                "TableCell",
                parent=base["BodyText"],
                fontName="Helvetica",
                fontSize=8,
                leading=10,
                textColor=colors.HexColor("#1f2937"),
            ),
        }

    # ------------------------------------------------------------------
    # Page furniture
    # ------------------------------------------------------------------
    @classmethod
    def page_callbacks(cls, title: str):
        """Return (on_first_page, on_later_pages) canvas callbacks."""

        def draw(canvas, doc):
            canvas.saveState()
            width, height = cls.PAGE_SIZE

            canvas.setFillColor(MUTED)
            canvas.setFont("Helvetica", 7.5)
            canvas.drawString(
                cls.MARGIN_LEFT,
                height - 12 * mm,
                (title or "ChatGenius AI report")[:100],
            )
            canvas.drawRightString(
                width - cls.MARGIN_RIGHT,
                height - 12 * mm,
                "ChatGenius AI",
            )
            canvas.setStrokeColor(BORDER)
            canvas.setLineWidth(0.5)
            canvas.line(
                cls.MARGIN_LEFT,
                height - 14 * mm,
                width - cls.MARGIN_RIGHT,
                height - 14 * mm,
            )

            canvas.drawCentredString(
                width / 2,
                10 * mm,
                f"Page {doc.page}",
            )
            canvas.line(
                cls.MARGIN_LEFT,
                13 * mm,
                width - cls.MARGIN_RIGHT,
                13 * mm,
            )
            canvas.restoreState()

        return draw, draw

    # ------------------------------------------------------------------
    # Section renderers
    # ------------------------------------------------------------------
    @classmethod
    def _paragraph(cls, text: str, style) -> Paragraph:
        return Paragraph(escape(str(text or "")), style)

    @classmethod
    def _bullets(cls, items: List[str], styles) -> List[Paragraph]:
        return [
            Paragraph(
                escape(str(item)),
                styles["bullet"],
                bulletText="•",
            )
            for item in items or []
            if str(item).strip()
        ]

    @classmethod
    def _table(cls, section: Dict[str, Any], styles) -> Table:
        headers = [
            str(item) for item in (section.get("headers") or [])
        ][:MAX_TABLE_COLUMNS]
        rows = [
            [str(cell) for cell in row][:MAX_TABLE_COLUMNS]
            for row in (section.get("rows") or [])[:MAX_TABLE_ROWS]
        ]

        if not headers and not rows:
            return None

        width = max(
            len(headers), max((len(row) for row in rows), default=0)
        )
        headers = (headers + [""] * width)[:width]

        data = [
            [
                Paragraph(escape(cell), styles["table_header"])
                for cell in headers
            ]
        ]
        for row in rows:
            padded = (row + [""] * width)[:width]
            data.append([
                Paragraph(escape(cell), styles["table_cell"])
                for cell in padded
            ])

        table = Table(data, repeatRows=1, hAlign="LEFT")
        table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), HEADER_BG),
            ("GRID", (0, 0), (-1, -1), 0.4, BORDER),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LEFTPADDING", (0, 0), (-1, -1), 4),
            ("RIGHTPADDING", (0, 0), (-1, -1), 4),
            ("TOPPADDING", (0, 0), (-1, -1), 2),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
        ]))
        return table

    @classmethod
    def _chart(cls, section: Dict[str, Any]) -> Drawing:
        items = []
        for item in (section.get("items") or [])[:MAX_CHART_ITEMS]:
            try:
                label, value = item
                items.append((str(label), float(value)))
            except (TypeError, ValueError):
                continue

        width = 480
        bar_height = 15
        height = max(24, len(items) * bar_height + 6)
        drawing = Drawing(width, height)

        max_value = max((value for _, value in items), default=0) or 1
        for index, (label, value) in enumerate(items):
            y = height - (index + 1) * bar_height
            bar_width = (width - 170) * (value / max_value)
            drawing.add(String(
                0, y + 3, label[:30], fontName="Helvetica", fontSize=7.5,
            ))
            drawing.add(Rect(
                145,
                y,
                max(1, bar_width),
                9,
                fillColor=ACCENT,
                strokeColor=None,
            ))
            drawing.add(String(
                149 + max(1, bar_width),
                y + 2.5,
                f"{value:g}",
                fontName="Helvetica",
                fontSize=7.5,
            ))

        return drawing

    @classmethod
    def _citation(
        cls, index: int, source: Dict[str, Any], styles
    ) -> Paragraph:
        title = source.get("title") or source.get("url") or (
            f"Document {source.get('document_id')}"
        )
        url = source.get("url")
        text = f"[{index}] {title}"
        if url:
            text += f" – {url}"
        if source.get("domain"):
            text += f" ({source['domain']})"
        return Paragraph(escape(text), styles["small"])

    @classmethod
    def section_flowables(
        cls, section: Dict[str, Any], styles
    ) -> List[Any]:
        kind = section.get("kind", "paragraph")
        flowables: List[Any] = []

        heading = section.get("heading")
        if heading:
            flowables.append(Paragraph(escape(str(heading)), styles["h1"]))

        if section.get("caption"):
            flowables.append(
                Paragraph(escape(str(section["caption"])), styles["small"])
            )
            flowables.append(Spacer(1, 3))

        if kind == "paragraph":
            for part in str(section.get("text") or "").split("\n\n"):
                if part.strip():
                    flowables.append(
                        cls._paragraph(part, styles["body"])
                    )
        elif kind == "bullets":
            flowables.extend(
                cls._bullets(section.get("items") or [], styles)
            )
        elif kind == "table":
            table = cls._table(section, styles)
            if table is not None:
                flowables.append(table)
        elif kind == "chart":
            flowables.append(cls._chart(section))
        elif kind == "citations":
            for index, source in enumerate(
                section.get("sources") or [], start=1
            ):
                if isinstance(source, dict):
                    flowables.append(
                        cls._citation(index, source, styles)
                    )
        elif kind == "kv":
            rows = section.get("rows") or []
            data = [
                [
                    Paragraph(escape(str(key)), styles["table_header"]),
                    Paragraph(escape(str(value)), styles["table_cell"]),
                ]
                for key, value in rows
            ]
            if data:
                table = Table(data, hAlign="LEFT", colWidths=[120, 360])
                table.setStyle(TableStyle([
                    ("GRID", (0, 0), (-1, -1), 0.4, BORDER),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("BACKGROUND", (0, 0), (0, -1), HEADER_BG),
                ]))
                flowables.append(table)

        flowables.append(Spacer(1, 8))
        return flowables

    @classmethod
    def build_story(cls, document) -> List[Any]:
        """Turn a ReportDocument into reportlab flowables."""
        styles = cls.styles()

        story: List[Any] = [
            Paragraph(escape(document.title), styles["title"]),
        ]
        if document.subtitle:
            story.append(
                Paragraph(escape(document.subtitle), styles["subtitle"])
            )

        for section in document.sections:
            flowables = cls.section_flowables(section, styles)
            if section.get("keep_together") and len(flowables) <= 6:
                story.append(KeepTogether(flowables))
            else:
                story.extend(flowables)

        return story
