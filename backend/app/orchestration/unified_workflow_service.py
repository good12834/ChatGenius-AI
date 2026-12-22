"""Unified multi-domain workflow service (Phase 12.2/12.6).

One entry point for planning and executing multi-domain requests. Execution
reuses the existing Supervisor (which in turn reuses the agent registry,
patch engine, approvals and persistence) - nothing is duplicated here.
"""

from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional

from app.agents.multi_agent.agent_context import AgentContext
from app.orchestration.domain_classifier import DomainClassifier
from app.orchestration.execution_plan_builder import ExecutionPlanBuilder

MAX_MESSAGE_CHARS = 50000


class UnifiedWorkflowService:
    def __init__(
        self,
        supervisor_factory: Optional[Callable[[], Any]] = None,
    ):
        self._supervisor_factory = supervisor_factory

    def _supervisor(self):
        if self._supervisor_factory is not None:
            return self._supervisor_factory()

        from app.agents.multi_agent import AgentSupervisor

        return AgentSupervisor()

    def preview(
        self, message: str, *, max_steps: int = 6
    ) -> Dict[str, Any]:
        text = (message or "").strip()
        if not text:
            raise ValueError("A message is required.")
        text = text[:MAX_MESSAGE_CHARS]

        classification = DomainClassifier.classify(text)
        plan = ExecutionPlanBuilder.build(
            text, classification, max_steps=max_steps
        )

        return {
            "classification": classification.to_dict(),
            "plan": plan.to_dict(),
        }

    def build_context_metadata(
        self, message: str, *, max_steps: int = 6
    ) -> Dict[str, Any]:
        """Preview plus supervisor metadata (plan, classification)."""
        preview = self.preview(message, max_steps=max_steps)
        return {
            "workflow_plan": preview["plan"],
            "classification": preview["classification"],
            "unified_workflow": True,
        }

    def run(
        self,
        *,
        user_id: int,
        message: str,
        conversation_id: Optional[int] = None,
        requested_model: str = "auto",
        agent_names: Optional[List[str]] = None,
        task_id: Optional[str] = None,
        emit=None,
        cancel_event=None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        text = (message or "").strip()
        if not text:
            raise ValueError("A message is required.")
        text = text[:MAX_MESSAGE_CHARS]

        classification = DomainClassifier.classify(text)
        plan = ExecutionPlanBuilder.build(text, classification)
        context_metadata = {
            "workflow_plan": plan.to_dict(),
            "classification": classification.to_dict(),
            "unified_workflow": True,
        }
        if metadata:
            context_metadata.update(metadata)

        context = AgentContext(
            user_id=user_id,
            conversation_id=conversation_id,
            message=text,
            requested_model=requested_model,
            metadata=context_metadata,
        )

        result = self._supervisor().run(
            context,
            agent_names=agent_names,
            task_id=task_id,
            emit=emit,
            cancel_event=cancel_event,
        )

        data = result.data or {}
        aggregation = data.get("aggregation") or {}

        return {
            "success": bool(result.success),
            "answer": result.answer,
            "error": result.error,
            "agents": data.get("agent_plan") or [],
            "steps": data.get("steps") or [],
            "sources": data.get("sources") or [],
            "completeness": data.get("completeness"),
            "task_id": data.get("task_id"),
            "classification": classification.to_dict(),
            "plan": plan.to_dict(),
            "coordination": data.get("coordination") or {},
            "workflow_state": data.get("workflow_state") or {},
            "artifacts": data.get("artifacts") or [],
            "artifact_handoffs": data.get("artifact_handoffs") or [],
            "shared_state": data.get("shared_state") or {},
            "verification": data.get("verification") or {},
            "conflicts": aggregation.get("conflicts") or [],
            "approval_requirements": data.get("approval_requirements") or [],
        }
