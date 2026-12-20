"""Configuration for one agent in the multi-agent core.

Identity (name/display name/description), capabilities (stable identifiers),
match keywords (used for relevance scoring), supported tools and permissions
are all declared here.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List

VALID_ROLES = ("specialist", "planner", "supervisor", "general")

# Permissions an agent may request. Tool-level read/write permissions are
# enforced separately by the tool registry.
VALID_PERMISSIONS = (
    "read",
    "write",
    "web",
    "model",
    "memory",
    "documents",
    "knowledge",
    "tools",
)

MAX_AGENT_NAME_CHARS = 60


@dataclass
class AgentConfig:
    """Static description of an agent's identity and limits."""

    name: str
    role: str = "specialist"
    display_name: str = ""
    description: str = ""
    capabilities: List[str] = field(default_factory=list)
    match_keywords: List[str] = field(default_factory=list)
    allowed_tools: List[str] = field(default_factory=list)
    permissions: List[str] = field(default_factory=list)
    max_steps: int = 5
    timeout_seconds: int = 120
    priority: int = 0
    enabled: bool = True

    def __post_init__(self):
        self.name = str(self.name or "").strip().lower()
        if not self.name:
            raise ValueError("Agent name is required.")
        if len(self.name) > MAX_AGENT_NAME_CHARS:
            raise ValueError("Agent name is too long.")

        self.role = (
            self.role if self.role in VALID_ROLES else "specialist"
        )
        self.display_name = " ".join(
            str(self.display_name or "").split()
        ) or f"{self.name.replace('_', ' ').title()} Agent"
        self.description = " ".join(str(self.description or "").split())

        self.capabilities = _unique_normalized(self.capabilities)
        self.match_keywords = _unique_lower(self.match_keywords)
        self.allowed_tools = _unique(
            str(item).strip() for item in self.allowed_tools
        )
        self.permissions = [
            permission
            for permission in _unique_lower(self.permissions)
            if permission in VALID_PERMISSIONS
        ]

        self.max_steps = max(1, int(self.max_steps))
        self.timeout_seconds = max(1, int(self.timeout_seconds))
        self.priority = int(self.priority)
        self.enabled = bool(self.enabled)

    @property
    def supported_tools(self) -> List[str]:
        return list(self.allowed_tools)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "AgentConfig":
        if not isinstance(data, dict):
            raise TypeError("Agent config must be a dictionary.")

        known = {
            "name",
            "role",
            "display_name",
            "description",
            "capabilities",
            "match_keywords",
            "allowed_tools",
            "permissions",
            "max_steps",
            "timeout_seconds",
            "priority",
            "enabled",
        }
        return cls(**{
            key: value for key, value in data.items() if key in known
        })

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "display_name": self.display_name,
            "role": self.role,
            "description": self.description,
            "capabilities": list(self.capabilities),
            "match_keywords": list(self.match_keywords),
            "supported_tools": self.supported_tools,
            "permissions": list(self.permissions),
            "max_steps": self.max_steps,
            "timeout_seconds": self.timeout_seconds,
            "priority": self.priority,
            "enabled": self.enabled,
        }


def _unique(values: Iterable[Any]) -> List[Any]:
    result: List[Any] = []
    for value in values:
        if value and value not in result:
            result.append(value)
    return result


def _unique_lower(values: Iterable[Any]) -> List[str]:
    return _unique(
        " ".join(str(value).lower().split())
        for value in values or ()
    )


def _unique_normalized(values: Iterable[Any]) -> List[str]:
    """Capability identifiers: lower snake-like tokens."""
    return _unique(
        "_".join(str(value).lower().replace("-", " ").split())
        for value in values or ()
    )
