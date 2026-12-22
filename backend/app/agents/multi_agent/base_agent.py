"""Base class shared by every specialized agent."""

from __future__ import annotations

import logging
import time
from abc import ABC, abstractmethod
from typing import Any, Dict, Optional

from app.agents.multi_agent.agent_config import AgentConfig
from app.agents.multi_agent.agent_context import AgentContext
from app.agents.multi_agent.agent_result import AgentResult

logger = logging.getLogger(__name__)

MAX_ANSWER_CHARS = 20000


class BaseAgent(ABC):
    """Runs one agent step and always returns an :class:`AgentResult`."""

    def __init__(self, config: AgentConfig):
        if not isinstance(config, AgentConfig):
            raise TypeError("An AgentConfig is required.")
        self.config = config

    @property
    def name(self) -> str:
        return self.config.name

    @property
    def capabilities(self):
        return list(self.config.capabilities)

    def can_handle(self, context: AgentContext) -> float:
        """Relevance score in [0, 1] for this request.

        The default is keyword matching over the declared match keywords
        (falling back to capability names). Specialized agents may override
        it with stronger rules.
        """
        if not self.config.enabled:
            return 0.0

        text = (context.message or "").lower()
        keywords = self.config.match_keywords or self.capabilities
        hits = sum(1 for keyword in keywords if keyword in text)
        if hits == 0:
            return 0.0
        return min(1.0, 0.5 * hits)

    @abstractmethod
    def handle(self, context: AgentContext) -> AgentResult:
        """Do the work for one request."""

    @staticmethod
    def is_cancelled(context: AgentContext) -> bool:
        """Whether the caller's cancellation event has been signalled."""
        event = context.metadata.get("cancel_event")
        return event is not None and event.is_set()

    @staticmethod
    def publish(context: AgentContext, key: str, value: Any) -> bool:
        """Publish a bounded value for later agents (shared blackboard)."""
        try:
            context.publish(key, value)
            return True
        except Exception:
            logger.warning("Could not publish shared state", exc_info=True)
            return False

    @staticmethod
    def read_shared(
        context: AgentContext, key: str, default: Any = None
    ) -> Any:
        try:
            return context.shared(key, default)
        except Exception:  # pragma: no cover - defensive
            return default

    def run(self, context: AgentContext) -> AgentResult:
        """Execute :meth:`handle` with error isolation and timing."""
        if not isinstance(context, AgentContext):
            return AgentResult.failure(
                self.name, "Invalid agent context."
            )

        if self.is_cancelled(context):
            return AgentResult.failure(
                self.name, "The agent was cancelled before it started."
            )

        started = time.perf_counter()

        try:
            result = self.handle(context)
        except Exception:
            logger.exception("Agent %s failed", self.name)
            result = AgentResult.failure(
                self.name,
                f"The {self.name} agent could not complete the request.",
            )

        if not isinstance(result, AgentResult):
            result = AgentResult.failure(
                self.name, "The agent returned an invalid result."
            )

        result.agent = self.name
        result.duration_ms = int(
            (time.perf_counter() - started) * 1000
        )
        if result.success and not result.answer and not result.data:
            result.success = False
            result.error = "The agent returned an empty answer."
        if not result.success and not result.error:
            result.error = "The agent could not complete the request."
        if len(result.answer) > MAX_ANSWER_CHARS:
            result.answer = result.answer[:MAX_ANSWER_CHARS]

        return result

    def describe(self) -> Dict[str, Any]:
        return {
            **self.config.to_dict(),
            "class": type(self).__name__,
        }
