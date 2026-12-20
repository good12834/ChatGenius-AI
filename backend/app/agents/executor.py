"""Execution stage of the Agent Core.

Runs an :class:`ExecutionPlan` task graph through the audited
:class:`ToolExecutionService` and emits SSE-friendly tool events.

Features:

* topological execution order (plans may list tasks out of dependency order),
* dependency gating (a task is skipped if a required dependency did not
  succeed; cyclic/unsatisfiable tasks are skipped rather than run),
* bounded per-task retries (``PlanStep.max_retries``) with ``tool_retry``
  events, exponential backoff between attempts, and one automatic retry for
  transient failures (timeouts, 429/503, connection errors) when
  ``AGENT_AUTO_RETRY_TRANSIENT`` is enabled,
* optional-task semantics (failure does not make reflection abort),
* one audited execution per attempt via ``ToolExecutionService``.

The executor never invokes tool handlers directly, so validation, confirmation
rules, rate limits, and audit logging stay in one place.
"""

from __future__ import annotations

import time
from typing import Any, Callable, Dict, List, Optional

from app.agents.contracts import ExecutionPlan, PlanStep, StepOutcome
from app.agents.observation import is_retryable_error
from app.agents.tool_chain import (
    ChainLink,
    ChainResolutionError,
    apply_chain_dependencies,
    build_chain_context,
    contains_references,
    resolve_arguments_with_metadata,
)
from app.services.tool_execution_service import ToolExecutionService

EmitFn = Callable[[str, Dict[str, Any]], None]
StepCompleteFn = Callable[
    [StepOutcome, List[StepOutcome], Dict[str, str]], None
]

MAX_ATTEMPTS = 5
AUTO_RETRY_LIMIT = 1


def _retry_settings():
    """(auto_retry_transient, backoff_ms, max_backoff_ms) from app config."""
    auto_retry, backoff_ms, max_backoff_ms = True, 250, 2000
    try:
        from flask import current_app, has_app_context

        if has_app_context():
            auto_retry = bool(
                current_app.config.get("AGENT_AUTO_RETRY_TRANSIENT", True)
            )
            backoff_ms = max(
                0,
                int(
                    current_app.config.get(
                        "AGENT_TOOL_RETRY_BACKOFF_MS", 250
                    )
                ),
            )
            max_backoff_ms = max(
                backoff_ms,
                int(
                    current_app.config.get(
                        "AGENT_TOOL_RETRY_BACKOFF_MAX_MS", 2000
                    )
                ),
            )
    except Exception:  # pragma: no cover - defensive
        pass
    return auto_retry, backoff_ms, max_backoff_ms


def retry_delay_ms(attempt, backoff_ms, max_backoff_ms):
    """Exponential backoff for the given (1-based) failed attempt."""
    if backoff_ms <= 0:
        return 0
    delay = backoff_ms * (2 ** max(0, attempt - 1))
    return min(delay, max_backoff_ms)


class PlanExecutor:
    """Executes planned tasks and records observed outcomes."""

    def __init__(
        self,
        *,
        max_steps: int = 5,
        tool_service=ToolExecutionService,
        enable_chaining: bool = True,
    ):
        self.max_steps = max_steps
        self.tool_service = tool_service
        self.enable_chaining = bool(enable_chaining)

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
        prior_outcomes: Optional[List[StepOutcome]] = None,
        on_step_complete: Optional[StepCompleteFn] = None,
        validate_steps: bool = False,
    ) -> List[StepOutcome]:
        """Run every dependency-ready task in ``plan`` and collect outcomes.

        ``prior_outcomes`` supplies earlier outcomes from the same agent turn
        (e.g. from a previous execution-loop iteration) so output references
        can resolve across iterations. ``validate_steps`` re-validates every
        step against the tool registry and confirmation gate before execution;
        the execution loop enables it for plans recovered from checkpoints so
        recovery can never bypass registry validation or approval gates.
        """
        outcomes: List[StepOutcome] = []
        prior = list(prior_outcomes or [])
        status_by_step: Dict[str, str] = {
            outcome.step.id: outcome.status for outcome in prior
        }
        if plan is None or not plan.steps:
            return outcomes

        effective_plan = plan
        if self.enable_chaining:
            # References implicitly depend on the step they read from, even
            # for manually constructed plans that omitted depends_on.
            effective_plan = apply_chain_dependencies(plan)
        selected = effective_plan.steps[: self.max_steps]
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
                outcome = self._run_step(
                    step,
                    user_id,
                    conversation_id,
                    emit=emit,
                    prior_outcomes=prior,
                    outcomes=outcomes,
                    validate_step=validate_steps,
                )

            status_by_step[step.id] = outcome.status
            outcomes.append(outcome)
            if on_step_complete is not None:
                try:
                    on_step_complete(outcome, list(outcomes), dict(status_by_step))
                except Exception:  # pragma: no cover - defensive callback
                    pass

        return outcomes

    # ------------------------------------------------------------------
    # Tool chaining
    # ------------------------------------------------------------------
    def _run_step(
        self,
        step: PlanStep,
        user_id: int,
        conversation_id: Optional[int],
        *,
        emit: Optional[EmitFn],
        prior_outcomes: List[StepOutcome],
        outcomes: List[StepOutcome],
        validate_step: bool = False,
    ) -> StepOutcome:
        if not contains_references(step.arguments):
            return self._execute_step(
                step,
                user_id,
                conversation_id,
                emit=emit,
                validate_step=validate_step,
            )

        if not self.enable_chaining:
            return self._chain_failure(
                step,
                "Tool chaining is disabled; output references cannot run.",
                "disabled",
                emit,
            )

        context = build_chain_context([*prior_outcomes, *outcomes])
        try:
            resolution = resolve_arguments_with_metadata(
                step.arguments, context
            )
        except ChainResolutionError as exc:
            return self._chain_failure(
                step,
                f"Tool chain resolution failed: {exc}",
                "resolution",
                emit,
                detail=str(exc),
            )

        resolved_arguments = resolution.arguments
        links: List[ChainLink] = []
        for reference in resolution.resolved_references:
            link = ChainLink(
                from_step=reference.get("step_id", ""),
                to_step=step.id,
                path=reference.get("path", ""),
                reference=reference.get("reference", ""),
                argument_path=reference.get("argument_path", "$"),
            )
            if link not in links:
                links.append(link)
        chain_metadata: Dict[str, Any] = {
            "references": list(resolution.resolved_references),
            "links": [link.to_dict() for link in links],
            "reference_count": len(resolution.references),
            "template_arguments": step.arguments,
        }

        valid, validation_error = self._validate_chained_arguments(
            step.tool, resolved_arguments
        )
        if not valid:
            return self._chain_failure(
                step,
                (
                    f"Resolved arguments for {step.tool} are invalid: "
                    f"{validation_error}"
                ),
                "validation",
                emit,
                resolved_arguments=resolved_arguments,
                chain=chain_metadata,
            )

        if emit is not None:
            emit(
                "chain_resolved",
                {
                    "step_id": step.id,
                    "tool_name": step.tool,
                    "tool": step.tool,
                    "arguments": resolved_arguments,
                    "template_arguments": step.arguments,
                    "references": list(resolution.resolved_references),
                    "links": chain_metadata["links"],
                    "reference_count": chain_metadata["reference_count"],
                },
            )

        return self._execute_step(
            step,
            user_id,
            conversation_id,
            emit=emit,
            arguments=resolved_arguments,
            resolved_arguments=resolved_arguments,
            chain=chain_metadata,
        )

    @staticmethod
    def _validate_chained_arguments(
        tool_name: str, arguments: Dict[str, Any]
    ):
        """Re-validate resolved values against the registry's boundary."""
        from app.agents.planner import validate_tool_arguments
        from app.tools.tool_registry import TOOLS

        tool = TOOLS.get(tool_name)
        if tool is None:
            return False, f"Unknown tool: {tool_name}"
        if tool.get("requires_confirmation"):
            return (
                False,
                f"Tool {tool_name} requires confirmation and cannot run "
                "autonomously.",
            )
        return validate_tool_arguments(tool_name, arguments)

    def _chain_failure(
        self,
        step: PlanStep,
        error: str,
        stage: str,
        emit: Optional[EmitFn],
        *,
        detail: str = "",
        resolved_arguments: Optional[Dict[str, Any]] = None,
        chain: Optional[Dict[str, Any]] = None,
    ) -> StepOutcome:
        outcome = StepOutcome(
            step=step,
            status="failed",
            error=error,
            resolved_arguments=resolved_arguments,
            chain=chain,
        )
        if emit is not None:
            emit(
                "chain_error",
                {
                    "step_id": step.id,
                    "tool_name": step.tool,
                    "tool": step.tool,
                    "arguments": (
                        resolved_arguments
                        if resolved_arguments is not None
                        else step.arguments
                    ),
                    "template_arguments": step.arguments,
                    "stage": stage,
                    "message": error,
                    "error": error,
                    "detail": detail or error,
                    "chain": chain,
                },
            )
            emit(
                "tool_result",
                {
                    "tool_name": step.tool,
                    "arguments": (
                        resolved_arguments
                        if resolved_arguments is not None
                        else step.arguments
                    ),
                    "template_arguments": step.arguments,
                    "status": "failed",
                    "step_id": step.id,
                    "optional": step.optional,
                    "error": error,
                    "chain": chain,
                    "attempts": 0,
                },
            )
            emit(
                "tool_error",
                {
                    "success": False,
                    "tool_name": step.tool,
                    "step_id": step.id,
                    "optional": step.optional,
                    "message": error,
                },
            )
        return outcome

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
        *,
        arguments: Optional[Dict[str, Any]] = None,
        resolved_arguments: Optional[Dict[str, Any]] = None,
        chain: Optional[Dict[str, Any]] = None,
        validate_step: bool = False,
    ) -> StepOutcome:
        step_arguments = (
            arguments if arguments is not None else step.arguments
        )
        if validate_step:
            valid, validation_error = self._validate_chained_arguments(
                step.tool, step_arguments
            )
            if not valid:
                error = (
                    f"Tool validation failed for {step.tool}: "
                    f"{validation_error}"
                )
                outcome = StepOutcome(
                    step=step,
                    status="failed",
                    error=error,
                    resolved_arguments=resolved_arguments,
                    chain=chain,
                )
                if emit is not None:
                    emit(
                        "tool_error",
                        {
                            "success": False,
                            "tool_name": step.tool,
                            "step_id": step.id,
                            "optional": step.optional,
                            "message": error,
                        },
                    )
                return outcome
        attempts = min(1 + max(0, int(step.max_retries or 0)), MAX_ATTEMPTS)
        auto_retry, backoff_ms, max_backoff_ms = _retry_settings()
        # Automatic transient retries only apply when the plan did not ask
        # for explicit retries.
        auto_retry = auto_retry and (step.max_retries or 0) <= 0
        auto_retries_used = 0

        if emit is not None:
            start_payload: Dict[str, Any] = {
                "tool_name": step.tool,
                "arguments": step_arguments,
                "status": "running",
                "step_id": step.id,
                "description": step.description,
                "optional": step.optional,
                "attempt": 1,
                "max_attempts": attempts,
            }
            if chain:
                start_payload["template_arguments"] = step.arguments
                start_payload["chain"] = chain
            emit("tool_start", start_payload)

        started = time.perf_counter()
        last_outcome: Optional[StepOutcome] = None
        last_execution: Dict[str, Any] = {}
        last_raised = False
        attempts_used = 0

        for attempt in range(1, MAX_ATTEMPTS + 1):
            attempts_used = attempt
            try:
                execution = self.tool_service.execute(
                    user_id=user_id,
                    tool_name=step.tool,
                    arguments=step_arguments,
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
                    resolved_arguments=resolved_arguments,
                    chain=chain,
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
                    resolved_arguments=resolved_arguments,
                    chain=chain,
                )

            if succeeded:
                break

            explicit_retry_left = attempt < attempts
            auto_retry_left = (
                auto_retry
                and auto_retries_used < AUTO_RETRY_LIMIT
                and attempt < MAX_ATTEMPTS
                and is_retryable_error(last_outcome.error)
            )

            if not (explicit_retry_left or auto_retry_left):
                break

            if auto_retry_left and not explicit_retry_left:
                auto_retries_used += 1

            retry_in_ms = retry_delay_ms(
                attempt, backoff_ms, max_backoff_ms
            )

            if emit is not None:
                emit(
                    "tool_retry",
                    {
                        "tool_name": step.tool,
                        "step_id": step.id,
                        "attempt": attempt,
                        "max_attempts": max(attempts, attempt + 1),
                        "status": "retrying",
                        "message": last_outcome.error,
                        "retryable": bool(
                            is_retryable_error(last_outcome.error)
                        ),
                        "auto": bool(
                            auto_retry_left and not explicit_retry_left
                        ),
                        "retry_in_ms": retry_in_ms,
                    },
                )

            if retry_in_ms > 0:
                time.sleep(retry_in_ms / 1000)

        assert last_outcome is not None
        last_outcome.duration_ms = int((time.perf_counter() - started) * 1000)
        succeeded = last_outcome.succeeded

        if emit is not None:
            result_payload: Dict[str, Any] = {
                "tool_name": step.tool,
                "arguments": step_arguments,
                "status": last_outcome.status,
                "step_id": step.id,
                "optional": step.optional,
                "execution": last_execution,
                "duration_ms": last_outcome.duration_ms,
                "attempts": attempts_used,
            }
            if chain:
                result_payload["template_arguments"] = step.arguments
                result_payload["chain"] = chain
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
