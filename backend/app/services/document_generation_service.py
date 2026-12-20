"""Builds a structured report document from multi-agent findings.

The document is provider-agnostic: it holds sections (paragraphs, bullets,
tables, charts, key/value pairs, citations) plus a Markdown rendering. It is
consumed by :mod:`pdf_generation_service` for PDFs and can be returned to the
UI directly.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from app.agents.multi_agent.agent_result import AgentResult

MAX_SECTION_CHARS = 6000
MAX_TABLE_ROWS = 30
MAX_CHART_ITEMS = 12
MAX_SUMMARY_CHARS = 1200

# Stable section titles, so PDF content tests never depend on model wording.
AGENT_TITLES = {
    "data": "Sales & Data Analysis",
    "research": "Research Findings",
    "knowledge": "Knowledge Base Findings",
    "document": "Document Analysis",
    "browser": "Web Findings",
    "memory": "Memory Context",
    "coding": "Code Analysis",
    "planning": "Plan",
    "general": "General",
}


@dataclass
class ReportDocument:
    title: str
    subtitle: str = ""
    sections: List[Dict[str, Any]] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "title": self.title,
            "subtitle": self.subtitle,
            "sections": self.sections,
            "metadata": self.metadata,
            "markdown": self.markdown(),
        }

    def markdown(self) -> str:
        lines = [f"# {self.title}"]
        if self.subtitle:
            lines += ["", f"_{self.subtitle}_"]

        for section in self.sections:
            heading = section.get("heading")
            if heading:
                lines += ["", f"## {heading}"]

            kind = section.get("kind")
            if kind == "paragraph":
                lines += ["", str(section.get("text") or "")]
            elif kind == "bullets":
                lines += [
                    f"- {item}" for item in section.get("items") or []
                ]
            elif kind == "table":
                headers = section.get("headers") or []
                if headers:
                    lines += [
                        "",
                        "| " + " | ".join(str(h) for h in headers) + " |",
                        "| " + " | ".join("---" for _ in headers) + " |",
                    ]
                    for row in section.get("rows") or []:
                        lines.append(
                            "| " + " | ".join(str(cell) for cell in row) + " |"
                        )
            elif kind == "chart":
                lines += ["```text", str(section.get("text") or ""), "```"]
            elif kind == "citations":
                lines += [
                    f"[{index}] {source.get('title') or source.get('url')}"
                    for index, source in enumerate(
                        section.get("sources") or [], start=1
                    )
                ]
            elif kind == "kv":
                lines += [
                    f"- **{key}**: {value}"
                    for key, value in section.get("rows") or []
                ]

        return "\n".join(lines).strip()


def _truncate(value: Any, limit: int = MAX_SECTION_CHARS) -> str:
    text = str(value or "")
    return text if len(text) <= limit else text[: limit - 1] + "…"


class DocumentGenerationService:
    """Normalizes supervisor findings into a report document."""

    @staticmethod
    def _column_table(columns: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
        if not columns:
            return None

        rows = []
        for column in columns[:MAX_TABLE_ROWS]:
            summary = ""
            if column.get("type") == "numeric":
                stats = column.get("stats") or {}
                summary = (
                    f"mean {stats.get('mean')}, median {stats.get('median')}, "
                    f"min {stats.get('min')}, max {stats.get('max')}"
                )
            else:
                summary = ", ".join(
                    f"{value} ({count})"
                    for value, count in column.get("top_values") or []
                )
            rows.append([
                column.get("name", ""),
                column.get("type", ""),
                column.get("non_empty", 0),
                column.get("missing", 0),
                column.get("unique", 0),
                summary,
            ])

        return {
            "heading": "Data profile",
            "kind": "table",
            "headers": [
                "Column", "Type", "Non-empty", "Missing", "Unique", "Summary"
            ],
            "rows": rows,
        }

    @staticmethod
    def _chart_sections(charts: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        sections = []
        for chart in charts[:3]:
            if not isinstance(chart, dict):
                continue
            items = []
            for item in (chart.get("items") or [])[:MAX_CHART_ITEMS]:
                if isinstance(item, (list, tuple)) and len(item) == 2:
                    items.append([item[0], item[1]])
            if not items:
                continue
            sections.append({
                "heading": f"Chart: {chart.get('title') or 'distribution'}",
                "kind": "chart",
                "items": items,
                "text": chart.get("text") or "",
            })
        return sections

    @classmethod
    def build(
        cls,
        *,
        title: str,
        request_text: str,
        agent_results: Optional[List[AgentResult]] = None,
        verification: Optional[Dict[str, Any]] = None,
        conflicts: Optional[List[Dict[str, Any]]] = None,
        sources: Optional[List[Dict[str, Any]]] = None,
        knowledge_status: Optional[str] = None,
        summary: str = "",
        metadata: Optional[Dict[str, Any]] = None,
        generated_at: Optional[datetime] = None,
    ) -> ReportDocument:
        results = list(agent_results or [])
        generated_at = generated_at or datetime.now(timezone.utc)

        sections: List[Dict[str, Any]] = [{
            "heading": "Request",
            "kind": "paragraph",
            "text": _truncate(request_text, 2000),
        }]

        executive = _truncate(summary or "", MAX_SUMMARY_CHARS)
        if not executive and results:
            executive = _truncate(results[0].answer, MAX_SUMMARY_CHARS)
        sections.append({
            "heading": "Executive Summary",
            "kind": "paragraph",
            "text": (
                executive
                or "No summary was produced for this request."
            ),
        })

        if knowledge_status:
            sections.append({
                "heading": "Knowledge Base",
                "kind": "paragraph",
                "text": (
                    "Attached knowledge base findings were included."
                    if knowledge_status == "included"
                    else (
                        "No knowledge base was attached, so the knowledge "
                        "comparison was skipped. No knowledge-base findings "
                        "were invented."
                    )
                ),
            })

        for result in results:
            if not isinstance(result, AgentResult):
                continue

            sections.append({
                "heading": AGENT_TITLES.get(
                    result.agent, f"{result.agent.title()} Agent"
                ),
                "kind": "paragraph",
                "text": _truncate(result.answer or result.error or ""),
            })

            data = result.data or {}

            if data.get("columns"):
                table = cls._column_table(data["columns"])
                if table is not None:
                    sections.append(table)

            sections.extend(cls._chart_sections(data.get("charts") or []))

            if data.get("entities"):
                sections.append({
                    "heading": f"{result.agent} entities",
                    "kind": "bullets",
                    "items": [
                        f"{item.get('name')} ({item.get('entity_type', 'ENTITY')})"
                        for item in data["entities"][:15]
                        if isinstance(item, dict)
                    ],
                })

        if conflicts:
            sections.append({
                "heading": "Potential conflicts",
                "kind": "bullets",
                "items": [
                    f"{conflict.get('agents', ['?', '?'])[0]} vs "
                    f"{conflict.get('agents', ['?', '?'])[1]}: "
                    f"\"{conflict.get('left')}\" / \"{conflict.get('right')}\""
                    for conflict in conflicts[:10]
                ],
            })

        if verification:
            rows = [
                ("Completeness", verification.get("completeness", "unknown")),
                (
                    "Required steps",
                    verification.get("required_steps", 0),
                ),
                (
                    "Completed required",
                    verification.get("completed_required", 0),
                ),
            ]
            failed_required = verification.get("failed_required") or []
            if failed_required:
                rows.append(("Failed required", ", ".join(failed_required)))
            skipped = verification.get("skipped_steps") or []
            if skipped:
                rows.append(("Skipped steps", ", ".join(skipped)))

            sections.append({
                "heading": "Verification & Conflicts",
                "kind": "kv",
                "rows": rows,
            })

        if sources:
            sections.append({
                "heading": "Sources & Citations",
                "kind": "citations",
                "sources": list(sources)[:50],
            })

        completeness = (verification or {}).get(
            "completeness", "unknown"
        )
        failed_required = (verification or {}).get("failed_required") or []
        conclusion = (
            f"This report was produced by {len(results)} agent(s). "
            f"Verification status: {completeness}. "
        )
        if failed_required:
            conclusion += (
                "The following required agent(s) could not complete: "
                + ", ".join(failed_required)
                + ". Their sections are missing rather than invented. "
            )
        if conflicts:
            conclusion += (
                f"{len(conflicts)} potential conflicting finding(s) are "
                "listed above and should be reviewed by a human. "
            )
        if knowledge_status != "included":
            conclusion += (
                "No knowledge-base comparison was included. "
            )
        conclusion += (
            "Source indicators are automated hints, not guarantees that "
            "the linked pages are accurate or independent."
        )

        sections.append({
            "heading": "Conclusion",
            "kind": "paragraph",
            "text": conclusion,
        })

        return ReportDocument(
            title=title,
            subtitle=(
                f"Generated by ChatGenius AI on "
                f"{generated_at.strftime('%d %B %Y, %H:%M')} UTC"
            ),
            sections=sections,
            metadata={
                "agent_count": len(results),
                "agents": [result.agent for result in results],
                "source_count": len(sources or []),
                "conflict_count": len(conflicts or []),
                "knowledge_status": knowledge_status,
                **(metadata or {}),
            },
        )
