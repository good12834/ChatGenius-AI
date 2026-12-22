"""Advanced agent coordination primitives (Phase 12.5).

This module provides two building blocks used by the supervisor:

* :class:`CoordinationTrace` - bounded, thread-safe observability for one run
  (timeline, delegation history, dependency graph, conflict/resolution
  records and supervisor decisions).
* :func:`normalize_recommendation` / :func:`resolve_delegation_target` -
  strict validation of agent-proposed delegations against the real registry.

Agent output is untrusted: recommendations never bypass registry checks,
availability (circuit breaker), cancellation, budgets or duplicate guards.
"""

from __future__ import annotations

import threading
import time
from typing import Any, Dict, List, Optional, Tuple

MAX_TIMELINE_EVENTS = 200
MAX_DELEGATION_HISTORY = 50
MAX_DEPENDENCY_ENTRIES = 100
MAX_CONFLICT_RECORDS = 20
MAX_DECISIONS = 100
MAX_RECOMMENDATIONS_PER_RESULT = 3
MAX_TASK_CHARS = 2000
MAX_REASON_CHARS = 300
MAX_NAME_CHARS = 100


def normalize_recommendation(raw: Any) -> Optional[Dict[str, str]]:
    """Turn an untrusted recommendation into a bounded dict (or None)."""
    if isinstance(raw, str):
        name = raw.strip()[:MAX_NAME_CHARS]
        return {"agent": name} if name else None
    if not isinstance(raw, dict):
        return None

    agent = str(raw.get("agent") or "").strip()[:MAX_NAME_CHARS]
    capability = str(raw.get("capability") or "").strip()[:MAX_NAME_CHARS]
    if not agent and not capability:
        return None

    task = str(raw.get("task") or "").strip()[:MAX_TASK_CHARS]
    reason = str(raw.get("reason") or "").strip()[:MAX_REASON_CHARS]
    normalized = {}
    if agent:
        normalized["agent"] = agent
    if capability:
        normalized["capability"] = capability
    if task:
        normalized["task"] = task
    if reason:
        normalized["reason"] = reason
    return normalized


def resolve_delegation_target(
    recommendation: Dict[str, str],
    registry: Any,
) -> Tuple[Optional[str], Optional[str]]:
    """Resolve an agent/capability recommendation to an enabled agent name.

    Returns ``(agent_name, None)`` on success or ``(None, reason)`` when the
    recommendation is invalid. Capability requests are resolved from the real
    registry (priority order), never invented.
    """
    agent_name = str(recommendation.get("agent") or "").strip().lower()
    capability = str(
        recommendation.get("capability") or ""
    ).strip().lower()

    if agent_name:
        agent = registry.get(agent_name)
        if agent is None:
            return None, f"Unknown agent: {agent_name}"
        if not agent.config.enabled:
            return None, f"Agent is disabled: {agent_name}"
        if capability and not any(
            capability in str(item).lower()
            for item in agent.capabilities
        ):
            return None, (
                f"Agent {agent_name} does not provide capability "
                f"{capability}"
            )
        return agent_name, None

    if not capability:
        return None, "Recommendation has no agent or capability"

    matches = [
        agent
        for agent in registry.find_by_capability(capability)
        if agent.config.enabled
    ]
    if not matches:
        return None, f"No agent provides capability: {capability}"
    return matches[0].name, None


class CoordinationTrace:
    """Bounded per-run observability record for multi-agent coordination."""

    def __init__(self, *, started: Optional[float] = None):
        self.started = (
            started if started is not None else time.perf_counter()
        )
        self._lock = threading.Lock()
        self._timeline: List[Dict[str, Any]] = []
        self._delegations: List[Dict[str, Any]] = []
        self._dependency_graph: List[Dict[str, Any]] = []
        self._conflicts: Dict[Tuple[Any, ...], Dict[str, Any]] = {}
        self._decisions: List[Dict[str, Any]] = []

    def elapsed_ms(self) -> int:
        return max(0, int((time.perf_counter() - self.started) * 1000))

    # ------------------------------------------------------------------
    # Timeline and decisions
    # ------------------------------------------------------------------
    def record_event(self, event_kind: str, **payload: Any) -> None:
        entry = {
            "event": str(event_kind),
            "elapsed_ms": self.elapsed_ms(),
            **payload,
        }
        with self._lock:
            self._timeline.append(entry)
            if len(self._timeline) > MAX_TIMELINE_EVENTS:
                del self._timeline[:-MAX_TIMELINE_EVENTS]

    def record_decision(
        self, action: str, reason: str = "", **payload: Any
    ) -> None:
        entry = {
            "action": str(action),
            "reason": str(reason)[:MAX_REASON_CHARS],
            "elapsed_ms": self.elapsed_ms(),
            **payload,
        }
        with self._lock:
            self._decisions.append(entry)
            if len(self._decisions) > MAX_DECISIONS:
                del self._decisions[:-MAX_DECISIONS]

    # ------------------------------------------------------------------
    # Delegation history
    # ------------------------------------------------------------------
    def record_delegation(
        self,
        *,
        source_agent: str,
        status: str,
        target_agent: Optional[str] = None,
        capability: Optional[str] = None,
        task: str = "",
        reason: str = "",
        rejection_reason: Optional[str] = None,
        step_id: Optional[str] = None,
        source_step_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        entry = {
            "source_agent": str(source_agent),
            "target_agent": (
                str(target_agent) if target_agent else None
            ),
            "capability": capability or None,
            "task_preview": str(task or "")[:200],
            "reason": str(reason or "")[:MAX_REASON_CHARS],
            "status": str(status),
            "rejection_reason": rejection_reason,
            "step_id": step_id,
            "source_step_id": source_step_id,
            "elapsed_ms": self.elapsed_ms(),
        }
        with self._lock:
            self._delegations.append(entry)
            if len(self._delegations) > MAX_DELEGATION_HISTORY:
                del self._delegations[:-MAX_DELEGATION_HISTORY]
        return entry

    def accepted_delegation_count(self) -> int:
        with self._lock:
            return sum(
                1
                for entry in self._delegations
                if entry.get("status") == "accepted"
            )

    # ------------------------------------------------------------------
    # Dependency graph
    # ------------------------------------------------------------------
    def record_dependency(self, step: Any) -> None:
        entry = {
            "step_id": getattr(step, "step_id", ""),
            "agent": getattr(step, "agent", ""),
            "depends_on": list(getattr(step, "depends_on", []) or []),
            "delegated_by": getattr(step, "delegated_by", None),
            "task_preview": str(getattr(step, "task", "") or "")[:200],
        }
        with self._lock:
            self._dependency_graph.append(entry)
            if len(self._dependency_graph) > MAX_DEPENDENCY_ENTRIES:
                del self._dependency_graph[:-MAX_DEPENDENCY_ENTRIES]

    # ------------------------------------------------------------------
    # Conflicts and resolutions
    # ------------------------------------------------------------------
    @staticmethod
    def _conflict_key(conflict: Dict[str, Any]) -> Tuple[Any, ...]:
        return (
            tuple(sorted(str(a) for a in conflict.get("agents") or [])),
            str(conflict.get("left") or ""),
            str(conflict.get("right") or ""),
        )

    def record_conflict(
        self,
        conflict: Dict[str, Any],
        *,
        resolution: str = "flagged_for_human_review",
        evidence_agent: Optional[str] = None,
    ) -> Dict[str, Any]:
        key = self._conflict_key(conflict)
        entry = {
            **{
                field: conflict.get(field)
                for field in (
                    "agents",
                    "similarity",
                    "left",
                    "right",
                    "signal",
                )
            },
            "resolution": str(resolution),
            "evidence_agent": evidence_agent,
        }
        with self._lock:
            existing = self._conflicts.get(key)
            if existing is None:
                self._conflicts[key] = entry
                if len(self._conflicts) > MAX_CONFLICT_RECORDS:
                    oldest = next(iter(self._conflicts))
                    self._conflicts.pop(oldest, None)
            else:
                if not (
                    existing.get("resolution") == "evidence_requested"
                    and entry["resolution"] == "flagged_for_human_review"
                ):
                    existing["resolution"] = entry["resolution"]
                if evidence_agent is not None:
                    existing["evidence_agent"] = evidence_agent
        return entry

    # ------------------------------------------------------------------
    def to_dict(self) -> Dict[str, Any]:
        with self._lock:
            delegations = [dict(item) for item in self._delegations]
            dependency_graph = [
                dict(item) for item in self._dependency_graph
            ]
            timeline = [dict(item) for item in self._timeline]
            conflicts = [dict(item) for item in self._conflicts.values()]
            decisions = [dict(item) for item in self._decisions]

        return {
            "delegations": delegations,
            "dependency_graph": dependency_graph,
            "timeline": timeline,
            "conflicts": conflicts,
            "decisions": decisions,
            "summary": {
                "accepted_delegations": sum(
                    1
                    for item in delegations
                    if item.get("status") == "accepted"
                ),
                "rejected_delegations": sum(
                    1
                    for item in delegations
                    if item.get("status") == "rejected"
                ),
                "conflicts": len(conflicts),
                "timeline_events": len(timeline),
                "decisions": len(decisions),
            },
        }
