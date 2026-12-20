"""Registry of available agents and capability matching."""

from __future__ import annotations

import logging
from typing import Dict, List, Optional, Tuple

from app.agents.multi_agent.agent_context import AgentContext
from app.agents.multi_agent.base_agent import BaseAgent

logger = logging.getLogger(__name__)


class AgentRegistry:
    """Stores agents by name and selects the best one for a request."""

    def __init__(self):
        self._agents: Dict[str, BaseAgent] = {}

    def register(
        self, agent: BaseAgent, *, replace: bool = False
    ) -> BaseAgent:
        if not isinstance(agent, BaseAgent):
            raise TypeError("Only BaseAgent instances can be registered.")

        name = agent.name
        if name in self._agents and not replace:
            raise ValueError(f"Agent '{name}' is already registered.")

        self._agents[name] = agent
        return agent

    def unregister(self, name: str) -> bool:
        return self._agents.pop(str(name or "").lower(), None) is not None

    def get(self, name: str) -> Optional[BaseAgent]:
        return self._agents.get(str(name or "").lower())

    def require(self, name: str) -> BaseAgent:
        agent = self.get(name)
        if agent is None:
            raise KeyError(f"Unknown agent: {name}")
        return agent

    def __contains__(self, name) -> bool:
        return self.get(name) is not None

    def __len__(self) -> int:
        return len(self._agents)

    @property
    def names(self) -> List[str]:
        return sorted(self._agents)

    def all(self, *, enabled_only: bool = True) -> List[BaseAgent]:
        agents = [
            agent
            for agent in self._agents.values()
            if agent.config.enabled or not enabled_only
        ]
        return sorted(
            agents,
            key=lambda agent: (-agent.config.priority, agent.name),
        )

    def find_by_capability(self, capability: str) -> List[BaseAgent]:
        wanted = str(capability or "").strip().lower()
        if not wanted:
            return []
        return [
            agent
            for agent in self.all()
            if any(wanted in item for item in agent.capabilities)
        ]

    def find_by_permission(self, permission: str) -> List[BaseAgent]:
        wanted = str(permission or "").strip().lower()
        if not wanted:
            return []
        return [
            agent
            for agent in self.all()
            if wanted in agent.config.permissions
        ]

    def catalog(self) -> Dict[str, Dict[str, object]]:
        """Declarative registry: identity, capabilities, tools, permissions."""
        return {
            agent.name: {
                "agent": agent.name,
                "name": agent.config.display_name,
                "role": agent.config.role,
                "description": agent.config.description,
                "capabilities": list(agent.config.capabilities),
                "supported_tools": agent.config.supported_tools,
                "permissions": list(agent.config.permissions),
                "priority": agent.config.priority,
                "enabled": agent.config.enabled,
                "class": type(agent).__name__,
            }
            for agent in self.all(enabled_only=False)
        }

    def best_match(
        self, context: AgentContext
    ) -> Tuple[Optional[BaseAgent], float]:
        """Highest-scoring enabled agent; ties go to priority then name."""
        best: Optional[BaseAgent] = None
        best_score = 0.0

        for agent in self.all():
            score = float(agent.can_handle(context) or 0.0)
            if score <= 0:
                continue
            if (
                best is None
                or score > best_score
                or (
                    score == best_score
                    and agent.config.priority > best.config.priority
                )
            ):
                best = agent
                best_score = score

        return best, best_score

    def select(
        self, context: AgentContext, limit: Optional[int] = None
    ) -> List[Tuple[BaseAgent, float]]:
        scored = [
            (agent, float(agent.can_handle(context) or 0.0))
            for agent in self.all()
        ]
        scored = [item for item in scored if item[1] > 0]
        scored.sort(key=lambda item: (-item[1], -item[0].config.priority))
        if isinstance(limit, int) and limit > 0:
            return scored[:limit]
        return scored

    def to_list(self) -> List[Dict[str, object]]:
        return [agent.describe() for agent in self.all(enabled_only=False)]


def build_default_registry() -> AgentRegistry:
    """Registry with every specialized agent, built lazily."""
    from app.agents.multi_agent.specialized import default_agents

    registry = AgentRegistry()
    for agent in default_agents():
        registry.register(agent)
    return registry
