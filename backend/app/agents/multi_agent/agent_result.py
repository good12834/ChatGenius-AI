"""Result object returned by every agent."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


@dataclass
class AgentResult:
    agent: str
    success: bool = True
    answer: str = ""
    data: Dict[str, Any] = field(default_factory=dict)
    error: Optional[str] = None
    events: List[Dict[str, Any]] = field(default_factory=list)
    tools_used: List[str] = field(default_factory=list)
    duration_ms: int = 0
    children: List["AgentResult"] = field(default_factory=list)

    def __post_init__(self):
        self.agent = str(self.agent or "agent")
        self.answer = str(self.answer or "")
        if not isinstance(self.data, dict):
            self.data = {}
        if not isinstance(self.events, list):
            self.events = []
        if not isinstance(self.tools_used, list):
            self.tools_used = []
        if not isinstance(self.children, list):
            self.children = []

    @classmethod
    def failure(
        cls,
        agent: str,
        error: str,
        *,
        data: Optional[Dict[str, Any]] = None,
        events: Optional[List[Dict[str, Any]]] = None,
    ) -> "AgentResult":
        return cls(
            agent=agent,
            success=False,
            answer="",
            error=str(error or "The agent could not complete the request."),
            data=data or {},
            events=events or [],
        )

    def to_dict(self, *, include_children: bool = True) -> Dict[str, Any]:
        payload = {
            "agent": self.agent,
            "success": self.success,
            "answer": self.answer,
            "data": dict(self.data),
            "error": self.error,
            "events": list(self.events),
            "tools_used": list(self.tools_used),
            "duration_ms": self.duration_ms,
        }
        if include_children:
            payload["children"] = [
                child.to_dict() for child in self.children
            ]
        return payload
