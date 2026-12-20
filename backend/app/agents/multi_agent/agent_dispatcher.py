"""Selects an agent for a request and runs it."""

from __future__ import annotations

import logging
from typing import Optional, Tuple

from app.agents.multi_agent.agent_communication import AgentCommunicationBus
from app.agents.multi_agent.agent_context import AgentContext
from app.agents.multi_agent.agent_message import AgentMessage
from app.agents.multi_agent.agent_registry import AgentRegistry
from app.agents.multi_agent.agent_result import AgentResult
from app.agents.multi_agent.agent_validator import AgentValidator
from app.agents.multi_agent.base_agent import BaseAgent

logger = logging.getLogger(__name__)


class UnknownAgentError(LookupError):
    """An explicitly requested agent is not registered."""


class NoAgentAvailable(LookupError):
    """No registered agent matched the request."""


class AgentDispatcher:
    """Routes a context to one agent and records the exchange."""

    def __init__(
        self,
        registry: AgentRegistry,
        *,
        bus: Optional[AgentCommunicationBus] = None,
        validator: Optional[AgentValidator] = None,
    ):
        if not isinstance(registry, AgentRegistry):
            raise TypeError("An AgentRegistry is required.")
        self.registry = registry
        self.bus = bus
        self.validator = validator

    def select(
        self,
        context: AgentContext,
        agent_name: Optional[str] = None,
    ) -> Tuple[BaseAgent, float]:
        if agent_name:
            agent = self.registry.get(agent_name)
            if agent is None:
                raise UnknownAgentError(f"Unknown agent: {agent_name}")
            return agent, 1.0

        agent, score = self.registry.best_match(context)
        if agent is None or score <= 0:
            raise NoAgentAvailable(
                "No specialized agent matched this request."
            )
        return agent, score

    def dispatch(
        self,
        context: AgentContext,
        agent_name: Optional[str] = None,
    ) -> AgentResult:
        agent, score = self.select(context, agent_name)

        request = AgentMessage(
            sender="dispatcher",
            recipient=agent.name,
            content=context.message,
            kind="request",
            task_id=str(context.metadata.get("task_id") or ""),
            user_id=context.user_id,
            payload={"score": score},
        )
        if self.bus is not None:
            self.bus.send(request)

        result = agent.run(context)
        result.data.setdefault("selection_score", score)

        if self.bus is not None:
            self.bus.send(
                AgentMessage.response_to(
                    request,
                    sender=agent.name,
                    content=result.answer,
                    message_type=(
                        "task_completed"
                        if result.success
                        else "task_failed"
                    ),
                    payload={
                        "success": result.success,
                        "error": result.error,
                        "tools_used": list(result.tools_used),
                    },
                )
            )

        if self.validator is not None:
            issues = self.validator.validate_result(result)
            if issues:
                result.data["validation_issues"] = issues

        return result
