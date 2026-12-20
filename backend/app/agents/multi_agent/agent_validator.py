"""Structural and safety validation for agent results and messages."""

from __future__ import annotations

import logging
import re
from typing import List, Optional

from app.agents.multi_agent.agent_message import AgentMessage
from app.agents.multi_agent.agent_result import AgentResult

logger = logging.getLogger(__name__)

# Common credential shapes: Google API keys, Bearer tokens, OpenAI-style keys.
_SECRET_PATTERN = re.compile(
    r"(AIza[0-9A-Za-z_\-]{20,}"
    r"|AQ\.[A-Za-z0-9_\-]{20,}"
    r"|sk-[A-Za-z0-9]{20,}"
    r"|Bearer\s+[A-Za-z0-9._\-]{20,})"
)

MAX_ANSWER_CHARS = 20000
MAX_ERROR_CHARS = 1000


class AgentValidationError(ValueError):
    """An agent result failed validation."""


class AgentValidator:
    """Checks results before they are aggregated or shown to a user."""

    def __init__(self, *, max_answer_chars: int = MAX_ANSWER_CHARS):
        self.max_answer_chars = max(200, int(max_answer_chars))

    def validate_result(
        self,
        result: AgentResult,
        *,
        allowed_tools: Optional[List[str]] = None,
    ) -> List[str]:
        issues: List[str] = []

        if not isinstance(result, AgentResult):
            return ["Result must be an AgentResult."]

        if not result.agent:
            issues.append("Result has no agent name.")

        if result.success:
            if not result.answer.strip() and not result.data:
                issues.append("Successful result has no answer or data.")
        elif not result.error:
            issues.append("Failed result has no error message.")

        if len(result.answer) > self.max_answer_chars:
            issues.append("Answer exceeds the maximum length.")

        if result.error and len(result.error) > MAX_ERROR_CHARS:
            issues.append("Error message exceeds the maximum length.")

        for text in (result.answer, result.error or ""):
            if _SECRET_PATTERN.search(text):
                issues.append("Result appears to contain a credential.")
                break

        sources = result.data.get("sources")
        if isinstance(sources, list):
            for source in sources:
                if not isinstance(source, dict):
                    issues.append("Source entry must be an object.")
                    continue
                url = str(source.get("url") or "")
                if url and not url.startswith(("http://", "https://")):
                    issues.append(f"Invalid source URL: {url[:80]}")

        if allowed_tools is not None:
            allowed = {str(tool) for tool in allowed_tools}
            extra = [
                tool for tool in result.tools_used if tool not in allowed
            ]
            if extra:
                issues.append(
                    "Tool(s) outside the allowlist: " + ", ".join(extra)
                )

        return issues

    def validate_message(self, message: AgentMessage) -> List[str]:
        if not isinstance(message, AgentMessage):
            return ["Message must be an AgentMessage."]

        issues: List[str] = []
        if _SECRET_PATTERN.search(message.content or ""):
            issues.append("Message appears to contain a credential.")
        if len(message.content) > MAX_ANSWER_CHARS:
            issues.append("Message content exceeds the maximum length.")
        return issues

    def ensure_valid(
        self,
        result: AgentResult,
        *,
        allowed_tools: Optional[List[str]] = None,
    ) -> AgentResult:
        issues = self.validate_result(result, allowed_tools=allowed_tools)
        if issues:
            raise AgentValidationError("; ".join(issues))
        return result
