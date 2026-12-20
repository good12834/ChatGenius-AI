"""Deterministic tool detection for the first version of the tool engine.

This router deliberately supports only recognisable calculation and
date/time requests. It does not attempt general natural-language planning,
so ambiguous queries (e.g. "compare prices in my documents") fall through to
the normal AI path rather than being misrouted to a tool.
"""

import re

from app.services.tool_execution_service import ToolExecutionService

# Requests that should trigger the current_time tool.
_TIME_PATTERNS = (
    r"\bwhat time is it\b",
    r"\bcurrent time\b",
    r"\bwhat is today's date\b",
    r"\bcurrent date\b",
)

# Simple arithmetic requests such as "calculate (12000 / 24)".
_CALCULATION_PATTERN = re.compile(
    r"(?:calculate|compute|what is|what's)\s+"
    r"([0-9\s()+\-*/%.]+)\??$",
    re.I,
)


class ToolRouter:
    @staticmethod
    def detect(message):
        """Return ``{"tool_name", "arguments"}`` if a tool applies, else None."""
        if not isinstance(message, str):
            return None

        text = message.strip()
        if not text:
            return None

        if any(re.search(pattern, text, re.I) for pattern in _TIME_PATTERNS):
            return {"tool_name": "current_time", "arguments": {}}

        match = _CALCULATION_PATTERN.search(text)
        if match:
            expression = match.group(1).strip()
            if expression:
                return {
                    "tool_name": "calculator",
                    "arguments": {"expression": expression},
                }

        return None

    @staticmethod
    def execute_if_needed(message, user_id, conversation_id=None):
        """Detect and execute a tool for ``message``.

        Returns ``None`` when no tool applies, otherwise a dict with the
        detected tool, its arguments, and the execution result.
        """
        detection = ToolRouter.detect(message)
        if detection is None:
            return None

        result = ToolExecutionService.execute(
            user_id=user_id,
            tool_name=detection["tool_name"],
            arguments=detection["arguments"],
            conversation_id=conversation_id,
        )
        return {
            "tool_name": detection["tool_name"],
            "arguments": detection["arguments"],
            "execution": result,
        }
