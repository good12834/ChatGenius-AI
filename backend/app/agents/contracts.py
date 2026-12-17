"""Shared data contracts for the ChatGenius Agent Core.

The agent core follows a small, explicit cycle:

    PLAN -> ACT -> OBSERVE -> REFLECT -> ANSWER

These dataclasses are the typed boundaries between the stages so the
planner, executor, and orchestrator stay independently testable.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional


class AgentPhase(str, Enum):
    """Lifecycle phases of an agent turn."""

    IDLE = "idle"
    PLANNING = "planning"
    EXECUTING = "executing"
    OBSERVING = "observing"
    REFLECTING = "reflecting"
    COMPLETED = "completed"
    FAILED = "failed"


class AgentState(str, Enum):
    """Backward-compatible alias for :class:`AgentPhase`."""

    PLANNING = "planning"
    EXECUTING = "executing"
    OBSERVING = "observing"
    REFLECTING = "reflecting"
    COMPLETED = "completed"
    FAILED = "failed"


class TaskStatus(str, Enum):
    """Execution status of a single task in a plan."""

    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    SKIPPED = "skipped"


@dataclass
class PlanStep:
    """A single executable task in an execution plan."""

    id: str
    tool: str
    arguments: Dict[str, Any] = field(default_factory=dict)
    description: str = ""
    optional: bool = False
    depends_on: List[str] = field(default_factory=list)
    max_retries: int = 0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "tool": self.tool,
            "arguments": self.arguments,
            "description": self.description,
            "optional": self.optional,
            "depends_on": list(self.depends_on),
            "max_retries": self.max_retries,
        }

    def public_dict(self) -> Dict[str, Any]:
        """Client-safe description used in SSE ``plan`` events."""
        return {
            "id": self.id,
            "tool": self.tool,
            "description": self.description,
            "optional": self.optional,
            "depends_on": list(self.depends_on),
        }


@dataclass
class ExecutionPlan:
    """Result of the planning stage: an ordered task graph."""

    intent: str = "general"
    steps: List[PlanStep] = field(default_factory=list)
    reasoning: str = ""
    plan_id: str = ""
    # "rule" (deterministic), "model" (LLM-assisted), or "empty".
    source: str = "rule"

    @property
    def is_empty(self) -> bool:
        return not self.steps

    @property
    def tool_names(self) -> List[str]:
        return [step.tool for step in self.steps]

    @property
    def task_count(self) -> int:
        return len(self.steps)

    def dependency_map(self) -> Dict[str, List[str]]:
        return {step.id: list(step.depends_on) for step in self.steps}

    def to_dict(self) -> Dict[str, Any]:
        return {
            "plan_id": self.plan_id,
            "intent": self.intent,
            "reasoning": self.reasoning,
            "source": self.source,
            "task_count": len(self.steps),
            "steps": [step.to_dict() for step in self.steps],
        }


@dataclass
class StepOutcome:
    """Observed result of executing one :class:`PlanStep`."""

    step: PlanStep
    status: str = "success"  # success | failed | skipped
    execution_id: Optional[int] = None
    result: Any = None
    error: Optional[str] = None
    duration_ms: int = 0

    @property
    def succeeded(self) -> bool:
        return self.status == "success"

    def to_tool_call(self) -> Dict[str, Any]:
        """Compact record persisted on assistant messages."""
        record: Dict[str, Any] = {
            "name": self.step.tool,
            "arguments": self.step.arguments,
            "execution_id": self.execution_id,
            "status": self.status,
        }
        if self.result is not None:
            record["result_summary"] = _summarize_result(self.result)
        if self.error:
            record["error"] = self.error
        return record

    def to_dict(self) -> Dict[str, Any]:
        return {
            "step": self.step.to_dict(),
            "status": self.status,
            "execution_id": self.execution_id,
            "result": self.result,
            "error": self.error,
            "duration_ms": self.duration_ms,
        }


@dataclass
class Reflection:
    """Verdict from the reflect stage."""

    verdict: str = "complete"  # complete | abort | continue
    reason: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {"verdict": self.verdict, "reason": self.reason}


def _summarize_result(result: Any, limit: int = 500) -> str:
    if isinstance(result, dict):
        detail = (
            result.get("result")
            if result.get("result") is not None
            else result.get("utc_time")
            if result.get("utc_time") is not None
            else result.get("content")
            if result.get("content") is not None
            else str(result)
        )
        text = str(detail)
    else:
        text = str(result)
    if len(text) > limit:
        return text[: limit - 3] + "..."
    return text
