"""Specialized agents used by the multi-agent core.

Each agent is a thin adapter over existing ChatGenius services; no AI
capability is duplicated here.
"""

from __future__ import annotations

from typing import List

from app.agents.multi_agent.base_agent import BaseAgent
from app.agents.multi_agent.specialized.browser_agent import BrowserAgent
from app.agents.multi_agent.specialized.coding_agent import CodingAgent
from app.agents.multi_agent.specialized.data_agent import DataAgent
from app.agents.multi_agent.specialized.document_agent import DocumentAgent
from app.agents.multi_agent.specialized.knowledge_agent import KnowledgeAgent
from app.agents.multi_agent.specialized.memory_agent import MemoryAgent
from app.agents.multi_agent.specialized.planning_agent import PlanningAgent
from app.agents.multi_agent.specialized.research_agent import ResearchAgent

__all__ = [
    "BrowserAgent",
    "CodingAgent",
    "DataAgent",
    "DocumentAgent",
    "KnowledgeAgent",
    "MemoryAgent",
    "PlanningAgent",
    "ResearchAgent",
    "default_agents",
]


def default_agents() -> List[BaseAgent]:
    return [
        PlanningAgent(),
        ResearchAgent(),
        CodingAgent(),
        DataAgent(),
        DocumentAgent(),
        BrowserAgent(),
        KnowledgeAgent(),
        MemoryAgent(),
    ]
