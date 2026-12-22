"""Unified multi-domain orchestration (Phase 12.2).

Classification and plan preview for every domain. Execution reuses the
existing Supervisor through ``/api/agents/chat``.
"""

from app.orchestration.agent_capability_registry import (
    AgentCapabilityRegistry,
    CapabilityEntry,
)
from app.orchestration.domain_classifier import (
    DOMAINS,
    TASK_KINDS,
    DomainClassification,
    DomainClassifier,
)
from app.orchestration.execution_plan_builder import (
    ExecutionPlanBuilder,
    UnifiedPlan,
)
from app.orchestration.unified_workflow_service import (
    UnifiedWorkflowService,
)

__all__ = [
    "AgentCapabilityRegistry",
    "CapabilityEntry",
    "DOMAINS",
    "DomainClassification",
    "DomainClassifier",
    "ExecutionPlanBuilder",
    "TASK_KINDS",
    "UnifiedPlan",
    "UnifiedWorkflowService",
]
