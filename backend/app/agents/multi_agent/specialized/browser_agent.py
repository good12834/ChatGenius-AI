"""Browser specialist.

Navigates supported websites, extracts page information (tables, articles,
links), searches websites and retrieves permitted downloads. Fetching is
domain-restricted and SSRF-protected by :class:`BrowserService`; downloads are
sensitive interactions and require explicit approval.
"""

from __future__ import annotations

import logging
import re
from typing import Any, Dict, List, Optional

from app.agents.multi_agent.agent_config import AgentConfig
from app.agents.multi_agent.agent_context import AgentContext
from app.agents.multi_agent.agent_result import AgentResult
from app.agents.multi_agent.base_agent import BaseAgent

logger = logging.getLogger(__name__)

MAX_ARTICLE_IN_ANSWER = 2500
MAX_TABLE_ROWS_IN_ANSWER = 10
MAX_TABLES_IN_ANSWER = 3
MAX_SEARCH_RESULTS = 8

_URL_PATTERN = re.compile(r"https?://[^\s<>\"']+", re.IGNORECASE)
DOWNLOAD_INTENT = re.compile(
    r"\b(download|retrieve|save|fetch the file|get the file)\b",
    re.IGNORECASE,
)


def extract_url(message: str) -> Optional[str]:
    match = _URL_PATTERN.search(message or "")
    if not match:
        return None
    return match.group(0).rstrip(").,;:!?")


def _table_markdown(table: Dict[str, Any]) -> str:
    headers = table.get("headers") or []
    rows = (table.get("rows") or [])[:MAX_TABLE_ROWS_IN_ANSWER]

    if not headers and rows:
        headers = [f"col_{index + 1}" for index in range(len(rows[0]))]

    lines = []
    if headers:
        lines.append("| " + " | ".join(headers) + " |")
        lines.append("| " + " | ".join("---" for _ in headers) + " |")
    for row in rows:
        padded = (list(row) + [""] * len(headers))[: len(headers)]
        lines.append("| " + " | ".join(padded) + " |")
    return "\n".join(lines)


class BrowserAgent(BaseAgent):
    """Fetches, extracts and searches web pages with restrictions."""

    def __init__(self):
        super().__init__(AgentConfig(
            name="browser",
            role="specialist",
            display_name="Browser Agent",
            description=(
                "Navigates supported websites, extracts tables and "
                "articles, searches the web and retrieves permitted "
                "downloads with approval."
            ),
            capabilities=[
                "web_navigation",
                "webpage_extraction",
                "table_extraction",
                "article_reading",
                "website_search",
                "download_retrieval",
                "dom_inspection",
                "form_interaction",
                "screenshot_capture",
            ],
            match_keywords=[
                "browse",
                "website",
                "url",
                "internet",
                "search online",
                "web",
                "link",
                "http",
                "download",
                "scrape",
            ],
            allowed_tools=[
                "browser_fetch",
                "web_search",
                "download",
                "browser_session",
            ],
            permissions=["web", "read"],
            priority=2,
        ))

    # ------------------------------------------------------------------
    # Approval for sensitive interactions
    # ------------------------------------------------------------------
    @staticmethod
    def _approved(context: AgentContext, details: Dict[str, Any]) -> bool:
        approval_fn = context.metadata.get("approval_fn")
        if callable(approval_fn):
            try:
                return bool(
                    approval_fn({
                        "name": "browser_download",
                        "arguments": details,
                    })
                )
            except Exception:
                logger.exception("Browser approval callback failed")
                return False

        emit = context.metadata.get("emit")

        try:
            from flask import has_app_context

            from app.services.approval_service import ApprovalService

            if has_app_context() and ApprovalService.enabled():
                request = ApprovalService.open_request(
                    user_id=context.user_id,
                    tool_name="browser_download",
                    arguments=details,
                    conversation_id=context.conversation_id,
                )
                if callable(emit):
                    emit("approval_required", {
                        **request,
                        "message": (
                            "Approval required to retrieve this download."
                        ),
                    })
                outcome = ApprovalService.wait_for(request["approval_id"])
                if callable(emit):
                    emit("approval_resolved", {
                        "approval_id": request["approval_id"],
                        "tool_name": "browser_download",
                        "approved": outcome.get("approved"),
                        "decision": outcome.get("decision"),
                        "reason": outcome.get("reason"),
                    })
                return bool(outcome.get("approved"))
        except Exception:
            logger.exception("Browser approval failed")

        return False

    # ------------------------------------------------------------------
    # Rendering
    # ------------------------------------------------------------------
    @staticmethod
    def _summary(page) -> str:
        data = page.to_dict()
        lines = [
            f"# {data['title'] or data['final_url']}",
            "",
            f"- URL: {data['final_url']}",
            f"- Content type: {data['content_type']}",
            f"- Size: {data['bytes']} bytes"
            + (" (truncated)" if data["truncated"] else ""),
            f"- Tables: {len(data['tables'])} · Links: {len(data['links'])}",
        ]

        if data.get("injection_signals"):
            lines += [
                "",
                "> ⚠ This page contains text that looks like instructions "
                f"({', '.join(data['injection_signals'][:3])}). It is treated "
                "as untrusted data and cannot trigger actions.",
            ]

        lines += [
            "",
            "## Article",
            "",
            (data["article"] or "(no readable text)")[
                :MAX_ARTICLE_IN_ANSWER
            ],
        ]

        for table in data["tables"][:MAX_TABLES_IN_ANSWER]:
            markdown = _table_markdown(table)
            if markdown:
                lines += ["", "## Table", "", markdown]

        if data["links"]:
            lines += ["", "## Links", ""]
            lines += [
                f"- [{link['text'] or link['url']}]({link['url']})"
                for link in data["links"][:10]
            ]

        return "\n".join(lines)

    # ------------------------------------------------------------------
    def _navigate(
        self, context: AgentContext, url: str, download: bool
    ) -> AgentResult:
        from app.services.browser_service import (
            BrowserError,
            BrowserService,
        )

        try:
            page = BrowserService.fetch(url, download=download)
        except BrowserError as error:
            return AgentResult.failure(self.name, str(error))

        if download:
            if not self._approved(context, {
                "url": page.final_url or page.url,
                "content_type": page.content_type,
            }):
                return AgentResult.failure(
                    self.name,
                    "Retrieving a download requires approval, and it was "
                    "not granted.",
                )

            content = page.article or page.text
            return AgentResult(
                agent=self.name,
                success=True,
                answer=(
                    f"Retrieved {page.content_type} from "
                    f"{page.final_url} ({page.bytes_read} bytes).\n\n"
                    f"```text\n{content[:4000]}\n```"
                ),
                data=page.to_dict(),
                tools_used=["browser_fetch", "download"],
            )

        return AgentResult(
            agent=self.name,
            success=True,
            answer=self._summary(page),
            data=page.to_dict(),
            tools_used=["browser_fetch"],
        )

    def _search(self, context: AgentContext) -> AgentResult:
        from app.services.web_fallback_service import WebFallbackService

        try:
            results = WebFallbackService.search(context.message)
        except Exception:
            logger.exception("Website search failed")
            return AgentResult.failure(
                self.name, "Web search is currently unavailable."
            )

        results = (results or [])[:MAX_SEARCH_RESULTS]
        if not results:
            return AgentResult.failure(
                self.name, "The web search returned no results."
            )

        answer = "\n".join(
            f"{index}. [{result['title']}]({result['url']})"
            f" — {result.get('snippet', '')[:160]}"
            for index, result in enumerate(results, start=1)
        )

        return AgentResult(
            agent=self.name,
            success=True,
            answer=f"## Web results\n\n{answer}",
            data={
                "results": results,
                "sources": [
                    {"title": item["title"], "url": item["url"]}
                    for item in results
                ],
            },
            tools_used=["web_search"],
        )

    def handle(self, context: AgentContext) -> AgentResult:
        url = extract_url(context.message)

        if url:
            return self._navigate(
                context,
                url,
                download=bool(DOWNLOAD_INTENT.search(context.message)),
            )

        return self._search(context)
