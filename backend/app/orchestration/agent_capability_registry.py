"""Agent capability registry for unified orchestration (Phase 12.2).

A thin, read-only view over the existing :class:`AgentRegistry` catalog: it
never registers or reconfigures agents.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional

from app.orchestration.domain_classifier import DOMAINS


@dataclass
class CapabilityEntry:
    name: str
    display_name: str = ""
    role: str = "specialist"
    capabilities: List[str] = field(default_factory=list)
    tools: List[str] = field(default_factory=list)
    permissions: List[str] = field(default_factory=list)
    enabled: bool = True

    def to_dict(self) -> Dict[str, object]:
        return {
            "name": self.name,
            "display_name": self.display_name,
            "role": self.role,
            "capabilities": list(self.capabilities),
            "tools": list(self.tools),
            "permissions": list(self.permissions),
            "enabled": self.enabled,
        }


class AgentCapabilityRegistry:
    def __init__(self, registry=None):
        if registry is None:
            from app.agents.multi_agent import build_default_registry

            registry = build_default_registry()
        self._registry = registry

    def all(self) -> List[CapabilityEntry]:
        catalog = self._registry.catalog()
        return [
            CapabilityEntry(
                name=item["agent"],
                display_name=item.get("name", ""),
                role=item.get("role", "specialist"),
                capabilities=list(item.get("capabilities") or []),
                tools=list(item.get("supported_tools") or []),
                permissions=list(item.get("permissions") or []),
                enabled=bool(item.get("enabled", True)),
            )
            for item in catalog.values()
        ]

    def get(self, name: str) -> Optional[CapabilityEntry]:
        wanted = str(name or "").strip().lower()
        return next(
            (entry for entry in self.all() if entry.name == wanted), None
        )

    def find_by_capability(self, capability: str) -> List[CapabilityEntry]:
        wanted = str(capability or "").strip().lower()
        if not wanted:
            return []
        return [
            entry
            for entry in self.all()
            if any(wanted in item for item in entry.capabilities)
        ]

    def for_domain(self, domain: str) -> List[CapabilityEntry]:
        wanted = str(domain or "").strip().lower()
        if wanted in ("", "general"):
            return [entry for entry in self.all() if entry.enabled]
        return [
            entry
            for entry in self.all()
            if entry.enabled
            and (
                entry.name == wanted
                or any(wanted in item for item in entry.capabilities)
            )
        ]

    def domain_map(self) -> Dict[str, List[str]]:
        return {
            domain: [entry.name for entry in self.for_domain(domain)]
            for domain in DOMAINS
        }
