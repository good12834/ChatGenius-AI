"""Execution stage of the Agent Core.

Runs an :class:`ExecutionPlan` task graph through the audited
:class:`ToolExecutionService` and emits SSE-friendly tool events.

Features:

* topological execution order (plans may list tasks out of dependency order),
* dependency gating (a task is skipped if a required dependency did not
  succeed; cyclic/unsatisfiable tasks are skipped rather than run),
* bounded per-task retries (``PlanStep.max_retries``) with ``tool_retry``
  events,
* optional-task semantics (failure does not make reflection abort),
* one audited execution per attempt via ``ToolExecutionService``.

The executor never invokes tool handlers directly, so validation, confirmation
rules, rate limits, and audit logging stay in one place.
"""

from __future__ import annotations

import time
from typing import Any, Callable, Dict, List, Optional

from app.agents.contracts import ExecutionPlan, PlanStep, StepOutcome
from app.services.tool_execution_service import ToolExecutionService

EmitFn = Callable[[str, Dict[str, Any]], None]

MAX_ATTEMPTS = 5


class PlanExecutor:
    """Executes planned tasks and records observed outcomes."""

    def __init__(
        self,
        *,
        max_steps: int = 5,
        tool_service=ToolExecutionService,
    ):
        self.max_steps = max_steps
        self.tool_service = tool_service

    # ------------------------------------------------------------------
    # Task-graph ordering
    # ------------------------------------------------------------------
    @staticmethod
    def order_steps(steps: List[PlanStep]) -> List[PlanStep]:
        """Topologically order steps while preserving declaration order.

        Unknown dependencies do not prevent ordering (they are handled as
        blocking during execution). Tasks in dependency cycles are returned in
        declaration order after the acyclic prefix so execution skips them
        instead of looping or running without prerequisites.
        """
        if not steps:
            return []

        positions = {step.id: index for index, step in enumerate(steps)}
        by_id = {step.id: step for step in steps}
        indegree = {step.id: 0 for step in steps}
        children: Dict[str, List[str]] = {step.id: [] for step in steps}

        for step in steps:
            seen_dependencies: set = set()
            for dependency in step.depends_on:
                if (
                    dependency in by_id
                    and dependency != step.id
                    and dependency not in seen_dependencies
                ):
                    seen_dependencies.add(dependency)
                    indegree[step.id] += 1
                    children[dependency].append(step.id)

        ready = sorted(
            (step_id for step_id, degree in indegree.items() if degree == 0),
            key=lambda step_id: positions[step_id],
        )
        ordered: List[PlanStep] = []
        visited: set = set()
        while ready:
            current = ready.pop(0)
            ordered.append(by_id[current])
            visited.add(current)
            for child in sorted(children[current], key=lambda cid: positions[cid]):
                indegree[child] -= 1
                if indegree[child] == 0:
                    ready.append(child)
            ready.sort(key=lambda step_id: positions[step_id])

        for step in steps:
            if step.id not in visited:
                ordered.append(step)
        return ordered

    # ------------------------------------------------------------------
    # Execution
    # ------------------------------------------------------------------
    def execute(
        self,
        plan: ExecutionPlan,
        *,
        user_id: int,
        conversation_id: Optional[int] = None,
        emit: Optional[EmitFn] = None,
    ) -> List[StepOutcome]:
        """Run every dependency-ready task in ``plan`` and collect outcomes."""
        outcomes: List[StepOutcome] = []
        status_by_step: Dict[str, str] = {}
        selected = plan.steps[: self.max_steps]
        ordered_steps = self.order_steps(selected)

        for step in ordered_steps:
            blocked = [
                dependency
                for dependency in step.depends_on
                if status_by_step.get(dependency) != "success"
            ]
            if blocked:
                outcome = self._skipped(step, blocked)
                if emit is not None:
                    emit(
                        "tool_result",
                        {
                            "tool_name": step.tool,
                            "arguments": step.arguments,
                            "status": "skipped",
                            "step_id": step.id,
                            "optional": step.optional,
                            "message": (
                                "Skipped because a required earlier step "
                                f"({blocked[0]}) did not succeed."
                            ),
                        },
                    )
            else:
                outcome = self._execute_step(
                    step, user_id, conversation_id, emit=emit
                )

            status_by_step[step.id] = outcome.status
            outcomes.append(outcome)

        return outcomes

    @staticmethod
    def _skipped(step: PlanStep, blocked: List[str]) -> StepOutcome:
        return StepOutcome(
            step=step,
            status="skipped",
            error=f"Skipped: dependency {blocked[0]} failed.",
        )

    def _execute_step(
        self,
        step: PlanStep,
        user_id: int,
        conversation_id: Optional[int],
        emit: Optional[EmitFn],
    ) -> StepOutcome:
        attempts = min(1 + max(0, int(step.max_retries or 0)), MAX_ATTEMPTS)

        if emit is not None:
            emit(
                "tool_start",
                {
                    "tool_name": step.tool,
                    "arguments": step.arguments,
                    "status": "running",
                    "step_id": step.id,
                    "description": step.description,
                    "optional": step.optional,
                    "attempt": 1,
                    "max_attempts": attempts,
                },
            )

        started = time.perf_counter()
        last_outcome: Optional[StepOutcome] = None
        last_execution: Dict[str, Any] = {}
        last_raised = False
        attempts_used = 0

        for attempt in range(1, attempts + 1):
            attempts_used = attempt
            try:
                execution = self.tool_service.execute(
                    user_id=user_id,
                    tool_name=step.tool,
                    arguments=step.arguments,
                    conversation_id=conversation_id,
                )
                last_raised = False
                last_execution = execution or {}
            except Exception:  # defensive: service should not raise
                last_raised = True
                last_execution = {
                    "success": False,
                    "error": "Tool execution failed.",
                }

            succeeded = bool(last_execution.get("success"))
            elapsed_ms = int((time.perf_counter() - started) * 1000)
            if succeeded:
                last_outcome = StepOutcome(
                    step=step,
                    status="success",
                    execution_id=last_execution.get("execution_id"),
                    result=last_execution.get("result"),
                    error=None,
                    duration_ms=elapsed_ms,
                )
            else:
                error_message = (
                    last_execution.get("error")
                    or ("Tool execution failed." if last_raised else "Tool failed.")
                )
                last_outcome = StepOutcome(
                    step=step,
                    status="failed",
                    execution_id=last_execution.get("execution_id"),
                    result=None,
                    error=str(error_message),
                    duration_ms=elapsed_ms,
                )

            if succeeded or attempt >= attempts:
                break

            if emit is not None:
                emit(
                    "tool_retry",
                    {
                        "tool_name": step.tool,
                        "step_id": step.id,
                        "attempt": attempt,
                        "max_attempts": attempts,
                        "status": "retrying",
                        "message": last_outcome.error,
                    },
                )

        assert last_outcome is not None
        last_outcome.duration_ms = int((time.perf_counter() - started) * 1000)
        succeeded = last_outcome.succeeded

        if emit is not None:
            result_payload: Dict[str, Any] = {
                "tool_name": step.tool,
                "arguments": step.arguments,
                "status": last_outcome.status,
                "step_id": step.id,
                "optional": step.optional,
                "execution": last_execution,
                "duration_ms": last_outcome.duration_ms,
                "attempts": attempts_used,
            }
            emit("tool_result", result_payload)
            if not succeeded:
                emit(
                    "tool_error",
                    {
                        "success": False,
                        "tool_name": step.tool,
                        "step_id": step.id,
                        "optional": step.optional,
                        "message": last_outcome.error or "Tool execution failed.",
                    },
                )

        return last_outcome
