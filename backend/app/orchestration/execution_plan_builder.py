"""Ordered execution plans from a classified request (Phase 12.2/12.6).

Plans are deterministic, bounded and include handoff dependencies between
cross-domain steps (e.g. Excel analysis -> research -> document/planning) so
artifacts can flow through the shared workflow state.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from app.orchestration.domain_classifier import (
    DomainClassification,
    DomainClassifier,
)

MAX_PLAN_STEPS = 6

# Actions that need human approval when the request asks for them.
_APPROVAL_AGENTS = ("browser", "coding", "document", "data")

# Cross-domain handoff edges: source domain -> downstream consumers.
_HANDOFF_EDGES = (
    ("data", "research"),
    ("data", "document"),
    ("data", "coding"),
    ("knowledge", "research"),
    ("knowledge", "document"),
    ("browser", "research"),
    ("browser", "document"),
    ("memory", "research"),
    ("research", "document"),
    ("coding", "document"),
)


@dataclass
class UnifiedPlan:
    task_kind: str = "question"
    domains: List[str] = field(default_factory=list)
    primary_domain: str = "general"
    steps: List[Dict[str, Any]] = field(default_factory=list)
    requires_approval: bool = False
    max_steps: int = MAX_PLAN_STEPS

    @property
    def approval_steps(self) -> List[Dict[str, Any]]:
        return [
            {
                "step_id": step.get("step_id"),
                "agent": step.get("agent"),
                "task": step.get("task"),
            }
            for step in self.steps
            if step.get("requires_approval")
        ]

    def to_dict(self) -> Dict[str, Any]:
        approval_steps = self.approval_steps
        return {
            "task_kind": self.task_kind,
            "domains": list(self.domains),
            "primary_domain": self.primary_domain,
            "steps": list(self.steps),
            "step_count": len(self.steps),
            "requires_approval": self.requires_approval,
            "approval_required": bool(approval_steps),
            "approval_steps": approval_steps,
            "handoff_count": sum(
                len(step.get("depends_on") or [])
                for step in self.steps
            ),
            "max_steps": self.max_steps,
            "execution_endpoint": "/api/agents/chat",
        }


class ExecutionPlanBuilder:
    @classmethod
    def build(
        cls,
        message: str,
        classification: Optional[DomainClassification] = None,
        *,
        max_steps: int = MAX_PLAN_STEPS,
    ) -> UnifiedPlan:
        from app.agents.multi_agent.specialized.planning_agent import (
            TASK_TEMPLATES,
            plan_supervisor_steps,
        )

        classification = classification or DomainClassifier.classify(
            message
        )
        cap = max(1, min(MAX_PLAN_STEPS, int(max_steps)))

        raw_steps: List[Dict[str, Any]] = [
            dict(step)
            for step in plan_supervisor_steps(message, max_steps=cap)
        ]
        planning_steps = [
            step for step in raw_steps if step.get("agent") == "planning"
        ]
        steps = [
            step for step in raw_steps if step.get("agent") != "planning"
        ]
        selected = [step.get("agent") for step in steps]

        # Reserve space for any planning steps so domain additions cannot
        # push the final organizing step out of the capped plan.
        domain_cap = max(0, cap - len(planning_steps))
        for domain in classification.domains:
            if len(steps) >= domain_cap:
                break
            if domain == "general" or domain in selected:
                continue
            steps.append({
                "agent": domain,
                "task": TASK_TEMPLATES.get(
                    domain, "Handle this part of the request."
                ),
            })
            selected.append(domain)

        steps = (steps + planning_steps)[:cap]

        # Order cross-domain sources before their consumers so the preview
        # and step ids reflect a valid handoff direction (e.g. data before
        # research/document). Stable Kahn sort preserves original order for
        # unrelated steps.
        present_agents = {str(step.get("agent") or "") for step in steps}
        incoming = {
            str(step.get("agent") or ""): set() for step in steps
        }
        for source_agent, target_agent in _HANDOFF_EDGES:
            if (
                source_agent in present_agents
                and target_agent in present_agents
                and source_agent != target_agent
            ):
                incoming[target_agent].add(source_agent)
        ordered_steps: List[Dict[str, Any]] = []
        remaining = list(steps)
        while remaining:
            picked = next(
                (
                    step
                    for step in remaining
                    if not (
                        incoming.get(str(step.get("agent") or ""), set())
                        & {
                            str(item.get("agent") or "")
                            for item in remaining
                        }
                    )
                ),
                remaining[0],
            )
            ordered_steps.append(picked)
            remaining.remove(picked)
        steps = ordered_steps

        for order, step in enumerate(steps, start=1):
            step["order"] = order
            step["step_id"] = f"step_{order}"
            step.setdefault("required", True)
            step["requires_approval"] = bool(
                classification.requires_approval
                and step.get("agent") in _APPROVAL_AGENTS
            )
            # Original planner dependencies reference pre-reorder indices;
            # dependencies are recomputed below from handoff edges.
            step.pop("depends_on", None)

        # Add cross-domain handoff dependencies (acyclic by construction).
        by_agent: Dict[str, str] = {}
        for step in steps:
            agent = str(step.get("agent") or "")
            if agent and agent not in by_agent:
                by_agent[agent] = step["step_id"]

        step_by_id = {step["step_id"]: step for step in steps}
        for source_agent, target_agent in _HANDOFF_EDGES:
            source_id = by_agent.get(source_agent)
            target_id = by_agent.get(target_agent)
            if not source_id or not target_id or source_id == target_id:
                continue
            target = step_by_id[target_id]
            deps = list(target.get("depends_on") or [])
            if source_id not in deps:
                deps.append(source_id)
            target["depends_on"] = deps

        # Planning/organizing steps always wait for all domain steps.
        domain_ids = [
            step["step_id"]
            for step in steps
            if step.get("agent") != "planning"
        ]
        for step in steps:
            if step.get("agent") != "planning":
                continue
            step["depends_on"] = list(domain_ids)

        # Record which agents feed each step (for preview UI/monitoring).
        agent_by_id = {
            step["step_id"]: step.get("agent") for step in steps
        }
        for step in steps:
            step["handoff_from"] = [
                agent_by_id[dep]
                for dep in step.get("depends_on") or []
                if dep in agent_by_id
            ]

        return UnifiedPlan(
            task_kind=classification.task_kind,
            domains=list(classification.domains),
            primary_domain=classification.primary_domain,
            steps=steps,
            requires_approval=classification.requires_approval,
            max_steps=cap,
        )
