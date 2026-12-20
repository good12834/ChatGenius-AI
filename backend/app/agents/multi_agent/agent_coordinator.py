"""Coordinates several agent delegations for one request."""

from __future__ import annotations

import logging
from typing import List, Optional

from app.agents.multi_agent.agent_communication import AgentCommunicationBus
from app.agents.multi_agent.agent_context import AgentContext
from app.agents.multi_agent.agent_dispatcher import (
    AgentDispatcher,
    UnknownAgentError,
)
from app.agents.multi_agent.agent_result import AgentResult

logger = logging.getLogger(__name__)


class AgentCoordinator:
    """Delegates work to agents and collects their results."""

    def __init__(
        self,
        dispatcher: AgentDispatcher,
        *,
        bus: Optional[AgentCommunicationBus] = None,
    ):
        self.dispatcher = dispatcher
        self.bus = bus

    def delegate(
        self,
        context: AgentContext,
        agent_name: Optional[str] = None,
    ) -> AgentResult:
        return self.dispatcher.dispatch(context, agent_name)

    def fan_out(
        self,
        context: AgentContext,
        agent_names: List[str],
        *,
        max_agents: int = 4,
    ) -> List[AgentResult]:
        """Run agents in order; an unknown name becomes a failed result."""
        results: List[AgentResult] = []

        for index, name in enumerate(list(agent_names)[: max(1, max_agents)]):
            step_context = context.child(
                metadata={"agent_index": index, "agent_name": name}
            )
            try:
                results.append(self.delegate(step_context, name))
            except UnknownAgentError as error:
                results.append(
                    AgentResult.failure("coordinator", str(error))
                )

        return results
