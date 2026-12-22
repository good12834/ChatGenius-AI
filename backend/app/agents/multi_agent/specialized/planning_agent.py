"""Planning specialist that turns a request into an agent plan."""

from __future__ import annotations

import re
from functools import lru_cache
from typing import List, Tuple

from app.agents.multi_agent.agent_config import AgentConfig
from app.agents.multi_agent.agent_context import AgentContext
from app.agents.multi_agent.agent_result import AgentResult
from app.agents.multi_agent.base_agent import BaseAgent

# Ordered rules: earlier matches win when the plan is capped.
PLAN_RULES: Tuple[Tuple[Tuple[str, ...], str, str], ...] = (
    (
        ("remember", "memory", "earlier", "previous", "recall", "last time"),
        "memory",
        "the request refers to earlier context",
    ),
    (
        ("pdf", "document", "attachment", "uploaded file"),
        "document",
        "the request is about attached documents",
    ),    (
        ("knowledge base", "rag", "entity", "knowledge graph"),
        "knowledge",
        "the request targets the knowledge base",
    ),
    (
        (
            "research", "compare", "latest", "news", "current",
            "source", "evidence", "market analysis",
        ),
        "research",
        "the request needs current multi-source information",
    ),
    (
        ("browse", "website", "url", "internet", "search online"),
        "browser",
        "the request needs a web page",
    ),
    (
        (
            "code", "python", "javascript", "react", "function",
            "error", "bug", "debug", "implement", "write",
        ),
        "coding",
        "the request involves code",
    ),
    (
        (
            "calculate", "compute", "sum", "average", "statistics",
            "data", "number", "excel", "spreadsheet", "csv", "json",
            "dataset", "chart",
        ),
        "data",
        "the request involves calculation or data",
    ),
)

# "Generate a professional PDF report" is an output request, not a document
# input, so it must not select the Document Agent on its own.
DOCUMENT_OUTPUT = re.compile(
    r"\b(?:generate|create|produce|make|write|download|professional)\b"
    r"[^.]{0,60}\bpdf\b|\bpdf\s+report\b",
    re.IGNORECASE,
)
DOCUMENT_INPUT = re.compile(
    r"\b(?:this|the|my|uploaded|attached)\s+(?:\w+\s+){0,2}pdf\b",
    re.IGNORECASE,
)

DEFAULT_MAX_PLAN_AGENTS = 2
DEFAULT_MAX_PLAN_STEPS = 6

TASK_TEMPLATES = {
    "memory": "Recall what was discussed earlier with this user.",
    "document": "Extract and summarize the relevant uploaded documents.",
    "knowledge": "Retrieve related information from the knowledge base.",
    "research": "Research the topic using current, verifiable sources.",
    "browser": "Look up the referenced web page or online information.",    "coding": "Analyze the request and produce or explain the code.",
    "data": "Perform the calculation or data analysis.",
}

REPORT_KEYWORDS = (
    "report",
    "compare",
    "comparison",
    "analyze",
    "analyse",
    "findings",
    "summary",
    "summarize",
)


@lru_cache(maxsize=256)
def _keyword_pattern(keyword: str):
    # Word boundaries so "sum" does not match inside "summarize".
    return re.compile(rf"\b{re.escape(keyword)}\b", re.IGNORECASE)


def _rule_matches(keywords: Tuple[str, ...], agent: str, text: str) -> bool:
    effective = keywords
    if (
        agent == "document"
        and DOCUMENT_OUTPUT.search(text)
        and not DOCUMENT_INPUT.search(text)
    ):
        effective = tuple(
            keyword for keyword in keywords if keyword != "pdf"
        )
    return any(_keyword_pattern(keyword).search(text) for keyword in effective)


def match_domains(message: str) -> List[Tuple[str, str]]:
    """Return (agent, reason) for every rule matching the message."""
    text = message or ""
    matches: List[Tuple[str, str]] = []
    for keywords, agent, reason in PLAN_RULES:
        if _rule_matches(keywords, agent, text):
            matches.append((agent, reason))
    return matches


def plan_agents(
    message: str,
    max_agents: int = DEFAULT_MAX_PLAN_AGENTS,
) -> Tuple[List[str], List[str]]:
    plan: List[str] = []
    reasons: List[str] = []

    for agent, reason in match_domains(message):
        if agent in plan:
            continue
        plan.append(agent)
        reasons.append(reason)

    return plan[: max(1, max_agents)], reasons


def plan_supervisor_steps(
    message: str,
    max_steps: int = DEFAULT_MAX_PLAN_STEPS,
) -> List[Dict[str, str]]:
    """Structured multi-agent plan: repeated agents and tasks are allowed."""
    text = message or ""
    steps: List[Dict[str, str]] = []

    for keywords, agent, _reason in PLAN_RULES:
        if _rule_matches(keywords, agent, text):
            steps.append({
                "agent": agent,
                "task": TASK_TEMPLATES.get(agent, "Handle this part of the request."),
            })

    report_requested = any(
        _keyword_pattern(keyword).search(text)
        for keyword in REPORT_KEYWORDS
    )

    if len(steps) >= 2 and report_requested:
        steps.append({
            "agent": "planning",
            "task": "Organize the findings into a comparison structure.",
            "depends_on": [
                f"step_{index}" for index in range(1, len(steps) + 1)
            ],
            # Planning can still organize the findings that did succeed.
            "allow_failed_dependencies": True,
        })

    return steps[: max(1, max_steps)]


class PlanningAgent(BaseAgent):
    """Deterministic planner over the specialized agent registry."""

    def __init__(self):
        super().__init__(AgentConfig(
            name="planning",
            role="planner",
            display_name="Planning Agent",
            description=(
                "Breaks a request into an ordered plan of specialized "
                "agents."
            ),
            capabilities=[
                "task_planning",
                "agent_selection",
            ],
            match_keywords=["plan", "steps", "break down", "workflow", "task"],
            allowed_tools=[],
            permissions=["read"],
            priority=10,
        ))

    def handle(self, context: AgentContext) -> AgentResult:
        plan, reasons = plan_agents(context.message)
        steps = plan_supervisor_steps(context.message)

        return AgentResult(
            agent=self.name,
            success=True,
            answer=(
                "Planned agents: " + ", ".join(plan)
                if plan
                else "No specialized agent matched."
            ),
            data={
                "agent_plan": plan,
                "agent_steps": steps,
                "reasons": reasons,
            },
        )
