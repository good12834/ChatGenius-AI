"""Multi-Agent Core for ChatGenius AI.

A registry of specialized agents, a thread-safe message bus, a dispatcher,
a coordinator and a supervisor. Specialized agents delegate to the existing
ChatGenius services (research, Gemini search, RAG, memory, model routing,
tool execution) instead of duplicating AI systems.
"""

from app.agents.multi_agent.agent_communication import AgentCommunicationBus
from app.agents.multi_agent.agent_config import AgentConfig
from app.agents.multi_agent.agent_context import AgentContext
from app.agents.multi_agent.agent_coordination import CoordinationTrace
from app.agents.multi_agent.agent_coordinator import AgentCoordinator
from app.agents.multi_agent.agent_dispatcher import (
    AgentDispatcher,
    NoAgentAvailable,
    UnknownAgentError,
)
from app.agents.multi_agent.agent_message import AgentMessage
from app.agents.multi_agent.agent_registry import (
    AgentRegistry,
    build_default_registry,
)
from app.agents.multi_agent.agent_result import AgentResult
from app.agents.multi_agent.agent_supervisor import AgentSupervisor
from app.agents.multi_agent.agent_validator import (
    AgentValidationError,
    AgentValidator,
)
from app.agents.multi_agent.base_agent import BaseAgent

__all__ = [
    "AgentCommunicationBus",
    "AgentConfig",
    "AgentContext",
    "AgentCoordinator",
    "AgentDispatcher",
    "CoordinationTrace",
    "AgentMessage",
    "AgentRegistry",
    "AgentResult",
    "AgentSupervisor",
    "AgentValidationError",
    "AgentValidator",
    "BaseAgent",
    "NoAgentAvailable",
    "UnknownAgentError",
    "build_default_registry",
]
