"""Bounded Agent Execution Loop for the ChatGenius Agent Core.

The planner produces an :class:`ExecutionPlan`; the executor runs individual
plans.  This module ties those stages together into an explicit, bounded
loop::

    execute current plan -> observe outcomes -> reflect -> decide next action

Each pass through the loop is one :class:`LoopIteration`.  A pass normally
executes the remaining steps of the current plan.  If reflection says the turn
is not finished (``continue`` / ``replan``) or all required work failed and a
replanner is available, the loop asks the replanner for a new plan, carries
forward the observations, and starts another iteration.

Safety properties:

* hard ``max_iterations``, ``max_tool_calls``, ``max_replans`` and optional
  time budgets,
* identical ``(tool, arguments)`` calls are never executed twice in one loop,
* repeated iterations with no successful outcome stop with ``stalled``,
* optional cancellation callback checked between iterations,
* every tool call still goes through :class:`PlanExecutor` and
  :class:`ToolExecutionService` (validation, confirmation gates, audit log).

The loop emits SSE-friendly ``loop_start``, ``loop_iteration``, ``loop_replan``
and ``loop_end`` events alongside the executor's tool events.
"""

from __future__ import annotations

import json
import time
import uuid
from dataclasses import dataclass, field, replace
from enum import Enum
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from app.agents.contracts import (
    ExecutionPlan,
    PlanStep,
    Reflection,
    StepOutcome,
)
from app.agents.executor import PlanExecutor
from app.agents.observation import ObservationBatch, ObservationEngine
from app.agents.planner import AgentPlanner
from app.agents.reflection import (
    ReflectionConfig,
    ReflectionEngine,
    ReflectionResult,
)
from app.agents.tool_chain import build_chain_links, build_chain_summary
from app.agents.task_persistence import (
    RECOVERABLE_TASK_STATUSES,
    TASK_AWAITING_ANSWER,
    TASK_CANCELLED,
    TASK_COMPLETED,
    TASK_FAILED,
    TASK_INTERRUPTED,
    TASK_RUNNING,
    TaskPersistence,
    iteration_from_dict,
    json_safe,
    loop_status_to_task_status,
    outcome_from_dict,
    plan_from_dict,
    plan_to_dict,
    reflection_from_dict,
)

EmitFn = Callable[[str, Dict[str, Any]], None]
ReplannerFn = Callable[["ReplanRequest"], Optional[ExecutionPlan]]
ReflectorFn = Callable[[List[StepOutcome], str], Reflection]
CancelFn = Callable[[], bool]


class LoopStatus(str, Enum):
    """Terminal state of an execution loop run."""

    COMPLETED = "completed"
    ABORTED = "aborted"
    FAILED = "failed"
    MAX_ITERATIONS = "max_iterations"
    MAX_TOOL_CALLS = "max_tool_calls"
    TOOL_BUDGET_EXCEEDED = "max_tool_calls"
    MAX_REPLANS = "max_replans"
    TIME_BUDGET_EXCEEDED = "time_budget_exceeded"
    TIME_BUDGET = "time_budget_exceeded"
    STALLED = "stalled"
    CANCELLED = "cancelled"


class LoopAction(str, Enum):
    """Action chosen after reflecting on an iteration's observations."""

    CONTINUE = "continue"
    REPLAN = "replan"
    COMPLETE = "complete"
    ABORT = "abort"
    STOP = "stop"


# Friendly alias used in some integrations.
LoopDecision = LoopAction


def _as_bool(value: Any, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on")
    if value is None:
        return default
    return bool(value)


def _as_int(value: Any, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _as_optional_int(value: Any) -> Optional[int]:
    if value is None or value == "":
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


@dataclass
class ExecutionLoopConfig:
    """Budgets and stop conditions for :class:`AgentExecutionLoop`."""

    max_iterations: int = 5
    max_tool_calls: int = 10
    max_replans: int = 2
    time_budget_ms: Optional[int] = None
    stall_limit: int = 2
    replan_on_failure: bool = True

    def __post_init__(self) -> None:
        self.max_iterations = max(1, _as_int(self.max_iterations, 5))
        self.max_tool_calls = max(0, _as_int(self.max_tool_calls, 10))
        self.max_replans = max(0, _as_int(self.max_replans, 2))
        self.stall_limit = max(1, _as_int(self.stall_limit, 2))
        self.replan_on_failure = _as_bool(self.replan_on_failure, True)
        if self.time_budget_ms is not None:
            self.time_budget_ms = max(0, _as_int(self.time_budget_ms, 0))

    @classmethod
    def from_config(
        cls,
        config: Optional[Mapping[str, Any]] = None,
        **overrides: Any,
    ) -> "ExecutionLoopConfig":
        """Build a config from Flask app config / env-derived settings."""

        def read(key: str, default: Any) -> Any:
            if not config:
                return default
            try:
                return config.get(key, default)
            except Exception:  # pragma: no cover - defensive mapping
                return default

        max_iterations = read(
            "AGENT_MAX_LOOP_ITERATIONS",
            read(
                "AGENT_LOOP_MAX_ITERATIONS",
                read("AGENT_MAX_ITERATIONS", 5),
            ),
        )
        max_tool_calls = read(
            "AGENT_MAX_LOOP_TOOL_CALLS",
            read(
                "AGENT_LOOP_MAX_TOOL_CALLS",
                read(
                    "AGENT_MAX_TOOL_CALLS",
                    read("AGENT_MAX_TOOL_STEPS", 10),
                ),
            ),
        )
        budget_ms = _as_optional_int(read("AGENT_LOOP_TIME_BUDGET_MS", None))
        if budget_ms is not None and budget_ms <= 0:
            budget_ms = None
        values: Dict[str, Any] = {
            "max_iterations": _as_int(max_iterations, 5),
            "max_tool_calls": _as_int(max_tool_calls, 10),
            "max_replans": _as_int(
                read(
                    "AGENT_MAX_REPLANS",
                    read("AGENT_LOOP_MAX_REPLANS", 2),
                ),
                2,
            ),
            "time_budget_ms": budget_ms,
            "stall_limit": _as_int(read("AGENT_LOOP_STALL_LIMIT", 2), 2),
            "replan_on_failure": _as_bool(
                read("AGENT_LOOP_REPLAN_ON_FAILURE", True), True
            ),
        }
        for key, value in overrides.items():
            if value is not None and key in values:
                values[key] = value
        return cls(**values)


@dataclass
class LoopIteration:
    """Observable record of one execute -> observe -> reflect pass."""

    iteration: int
    plan_id: str = ""
    outcomes: List[StepOutcome] = field(default_factory=list)
    observations: Optional[ObservationBatch] = None
    reflection: Optional[Reflection] = None
    action: str = LoopAction.COMPLETE.value
    reason: str = ""
    status: str = "completed"
    replanned: bool = False
    next_plan_id: Optional[str] = None
    duration_ms: int = 0
    iteration_id: str = ""

    @property
    def tool_names(self) -> List[str]:
        return [outcome.step.tool for outcome in self.outcomes]

    @property
    def successful_steps(self) -> int:
        return sum(1 for outcome in self.outcomes if outcome.succeeded)

    @property
    def failed_steps(self) -> int:
        return sum(
            1
            for outcome in self.outcomes
            if outcome.status == "failed"
        )

    @property
    def skipped_steps(self) -> int:
        return sum(
            1
            for outcome in self.outcomes
            if outcome.status == "skipped"
        )

    def to_dict(self) -> Dict[str, Any]:
        return {
            "iteration_id": self.iteration_id,
            "iteration": self.iteration,
            "plan_id": self.plan_id,
            "action": self.action,
            "status": self.status,
            "reason": self.reason,
            "replanned": self.replanned,
            "next_plan_id": self.next_plan_id,
            "tool_names": self.tool_names,
            "outcomes": [outcome.to_dict() for outcome in self.outcomes],
            "outcome_count": len(self.outcomes),
            "observations": (
                self.observations.to_dict() if self.observations else None
            ),
            "successful_steps": self.successful_steps,
            "failed_steps": self.failed_steps,
            "skipped_steps": self.skipped_steps,
            "reflection": (
                self.reflection.to_dict() if self.reflection else None
            ),
            "duration_ms": self.duration_ms,
        }


@dataclass
class ReplanRequest:
    """Context handed to a replanner callback after an iteration."""

    loop_id: str
    iteration: int
    message: str
    plan: ExecutionPlan
    outcomes: List[StepOutcome] = field(default_factory=list)
    last_outcomes: List[StepOutcome] = field(default_factory=list)
    reflection: Optional[Reflection] = None
    tool_calls_used: int = 0
    replans_used: int = 0

    @property
    def successful_steps(self) -> int:
        return sum(1 for outcome in self.outcomes if outcome.succeeded)

    @property
    def previous_plan(self) -> ExecutionPlan:
        return self.plan

    @property
    def failed_steps(self) -> int:
        return sum(
            1
            for outcome in self.outcomes
            if outcome.status == "failed"
        )

    @property
    def skipped_steps(self) -> int:
        return sum(
            1
            for outcome in self.outcomes
            if outcome.status == "skipped"
        )


@dataclass
class ExecutionLoopResult:
    """Outcome of running the execution loop for one agent turn."""

    loop_id: str = ""
    status: LoopStatus = LoopStatus.COMPLETED
    iterations: List[LoopIteration] = field(default_factory=list)
    outcomes: List[StepOutcome] = field(default_factory=list)
    reflection: Optional[Reflection] = None
    final_plan: Optional[ExecutionPlan] = None
    stop_reason: str = ""
    replans: int = 0
    tool_call_count: int = 0
    duration_ms: int = 0
    task_id: Optional[str] = None
    checkpoint_count: int = 0
    resumed: bool = False
    resumed_from_checkpoint: Optional[int] = None

    @property
    def succeeded(self) -> bool:
        return self.status == LoopStatus.COMPLETED

    @property
    def completed(self) -> bool:
        return self.status == LoopStatus.COMPLETED

    @property
    def verdict(self) -> str:
        return self.reflection.verdict if self.reflection else self.status.value

    @property
    def observations(self) -> ObservationBatch:
        batches = [
            iteration.observations
            for iteration in self.iterations
            if iteration.observations is not None
        ]
        return ObservationEngine.merge(batches)

    @property
    def iteration_count(self) -> int:
        return len(self.iterations)

    @property
    def plan(self) -> Optional[ExecutionPlan]:
        return self.final_plan

    @property
    def tool_calls(self) -> List[Dict[str, Any]]:
        return [outcome.to_tool_call() for outcome in self.outcomes]

    @property
    def successful_steps(self) -> int:
        return sum(1 for outcome in self.outcomes if outcome.succeeded)

    @property
    def failed_steps(self) -> int:
        return sum(
            1 for outcome in self.outcomes if outcome.status == "failed"
        )

    @property
    def skipped_steps(self) -> int:
        return sum(
            1 for outcome in self.outcomes if outcome.status == "skipped"
        )

    def to_dict(self) -> Dict[str, Any]:
        final_plan = self.final_plan
        chain = (
            build_chain_summary(
                final_plan.plan_id, build_chain_links(final_plan)
            )
            if final_plan is not None
            else None
        )
        return {
            "loop_id": self.loop_id,
            "status": self.status.value,
            "stop_reason": self.stop_reason,
            "iterations": [item.to_dict() for item in self.iterations],
            "iteration_count": self.iteration_count,
            "replans": self.replans,
            "tool_call_count": self.tool_call_count,
            "outcomes": [outcome.to_dict() for outcome in self.outcomes],
            "observations": self.observations.to_dict(),
            "tool_calls": self.tool_calls,
            "successful_steps": self.successful_steps,
            "failed_steps": self.failed_steps,
            "skipped_steps": self.skipped_steps,
            "reflection": (
                self.reflection.to_dict() if self.reflection else None
            ),
            "final_plan": (
                final_plan.to_dict() if final_plan else None
            ),
            "chain": chain,
            "task_id": self.task_id,
            "checkpoint_count": self.checkpoint_count,
            "resumed": self.resumed,
            "resumed_from_checkpoint": self.resumed_from_checkpoint,
            "duration_ms": self.duration_ms,
        }


def _step_signature(
    step: PlanStep,
    arguments: Optional[Dict[str, Any]] = None,
) -> str:
    """Stable call signature used to prevent duplicate tool executions."""

    effective_arguments = (
        arguments if arguments is not None else step.arguments
    )
    try:
        serialized = json.dumps(
            effective_arguments or {},
            sort_keys=True,
            separators=(",", ":"),
            default=str,
        )
    except Exception:  # pragma: no cover - defensive
        serialized = repr(effective_arguments)
    return f"{step.tool}|{serialized}"


class AgentExecutionLoop:
    """Runs bounded execute/observe/reflect/replan iterations for a turn."""

    def __init__(
        self,
        *,
        executor: Optional[PlanExecutor] = None,
        planner: Optional[AgentPlanner] = None,
        config: Optional[ExecutionLoopConfig] = None,
        max_iterations: Optional[int] = None,
        max_tool_calls: Optional[int] = None,
        max_replans: Optional[int] = None,
        stall_limit: Optional[int] = None,
        time_budget_ms: Optional[int] = None,
        replan_on_failure: Optional[bool] = None,
        reflector: Optional[ReflectorFn] = None,
        replanner: Optional[ReplannerFn] = None,
        observer: Optional[ObservationEngine] = None,
        reflection_engine: Optional[ReflectionEngine] = None,
        reflection_config: Optional[ReflectionConfig] = None,
        task_store: Optional[Any] = None,
        enable_task_persistence: Optional[bool] = None,
    ):
        base = config or ExecutionLoopConfig()
        overrides: Dict[str, Any] = {}
        if max_iterations is not None:
            overrides["max_iterations"] = max_iterations
        if max_tool_calls is not None:
            overrides["max_tool_calls"] = max_tool_calls
        if max_replans is not None:
            overrides["max_replans"] = max_replans
        if stall_limit is not None:
            overrides["stall_limit"] = stall_limit
        if time_budget_ms is not None:
            overrides["time_budget_ms"] = time_budget_ms
        if replan_on_failure is not None:
            overrides["replan_on_failure"] = replan_on_failure
        self.config = replace(base, **overrides) if overrides else base
        self.executor = executor or PlanExecutor(
            max_steps=max(1, self.config.max_tool_calls or 5)
        )
        self.planner = planner or AgentPlanner(
            max_steps=max(1, self.config.max_tool_calls or 5)
        )
        self.reflector = reflector
        self.replanner = replanner
        self.observer = observer
        self.task_store = task_store or TaskPersistence
        self.enable_task_persistence = enable_task_persistence
        if self.observer is None:
            resolved_observer = ObservationEngine()
            try:
                from flask import current_app, has_app_context

                if has_app_context():
                    resolved_observer = ObservationEngine.from_config(
                        current_app.config
                    )
            except Exception:  # pragma: no cover - defensive
                pass
            self.observer = resolved_observer
        if reflection_engine is not None:
            self.reflection_engine = reflection_engine
        else:
            resolved_config = reflection_config
            if resolved_config is None:
                resolved_config = ReflectionConfig()
                try:
                    from flask import current_app, has_app_context

                    if has_app_context():
                        resolved_config = ReflectionConfig.from_config(
                            current_app.config
                        )
                except Exception:  # pragma: no cover - defensive
                    pass
            self.reflection_engine = ReflectionEngine(
                observer=self.observer,
                config=resolved_config,
            )

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------
    def execute(
        self,
        plan: ExecutionPlan,
        *,
        user_id: int,
        conversation_id: Optional[int] = None,
        message: str = "",
        emit: Optional[EmitFn] = None,
        replanner: Optional[ReplannerFn] = None,
        reflector: Optional[ReflectorFn] = None,
        cancel: Optional[CancelFn] = None,
        replan_on_failure: Optional[bool] = None,
        task_id: Optional[str] = None,
        resume_task_id: Optional[str] = None,
        defer_completion: bool = False,
        emit_resume_event: bool = True,
    ) -> ExecutionLoopResult:
        """Alias for :meth:`run` for callers that prefer imperative naming."""

        return self.run(
            plan,
            user_id=user_id,
            conversation_id=conversation_id,
            message=message,
            emit=emit,
            replanner=replanner,
            reflector=reflector,
            cancel=cancel,
            replan_on_failure=replan_on_failure,
            task_id=task_id,
            resume_task_id=resume_task_id,
            defer_completion=defer_completion,
            emit_resume_event=emit_resume_event,
        )

    def run(
        self,
        plan: ExecutionPlan,
        *,
        user_id: int,
        conversation_id: Optional[int] = None,
        message: str = "",
        emit: Optional[EmitFn] = None,
        replanner: Optional[ReplannerFn] = None,
        reflector: Optional[ReflectorFn] = None,
        cancel: Optional[CancelFn] = None,
        replan_on_failure: Optional[bool] = None,
        task_id: Optional[str] = None,
        resume_task_id: Optional[str] = None,
        defer_completion: bool = False,
        emit_resume_event: bool = True,
    ) -> ExecutionLoopResult:
        """Execute ``plan`` until complete, aborted, replanned, or bounded.

        When task persistence is available, the loop creates/updates an
        :class:`~app.models.agent_task.AgentTask` and writes a checkpoint at
        every meaningful boundary (planned, step completed, iteration
        completed, replanned, finalized). Passing ``resume_task_id`` resumes
        from the task's latest checkpoint without repeating recorded steps.
        """

        cfg = self.config
        safe_emit: EmitFn = emit or (lambda name, payload: None)
        loop_id = f"loop_{uuid.uuid4().hex[:10]}"
        started = time.perf_counter()
        current_plan = plan or ExecutionPlan()
        iterations: List[LoopIteration] = []
        all_outcomes: List[StepOutcome] = []
        executed_signatures: set = set()
        recorded_skipped_signatures: set = set()
        status_by_step: Dict[str, str] = {}
        last_reflection: Optional[Reflection] = None
        replans = 0
        tool_calls_used = 0
        no_progress_iterations = 0
        resumed = False
        resumed_from_checkpoint: Optional[int] = None
        stored_task = None
        checkpoint_count = 0
        base_duration_ms = 0
        run_tool_call_offset = 0
        run_iteration_offset = 0
        run_replan_offset = 0
        recorded_outcome_ids: set = set()
        replay_state: Dict[str, Any] = {}
        replan_allowed_on_failure = (
            cfg.replan_on_failure
            if replan_on_failure is None
            else bool(replan_on_failure)
        )
        store = self.task_store or TaskPersistence
        persistence_enabled = self.enable_task_persistence
        if persistence_enabled is None:
            try:
                persistence_enabled = TaskPersistence.persistence_enabled()
            except Exception:  # pragma: no cover - defensive
                persistence_enabled = False
        if self.enable_task_persistence is False:
            persistence_enabled = False
        try:
            store_ready = bool(persistence_enabled) and (
                TaskPersistence.available()
                if store is TaskPersistence
                else True
            )
        except Exception:  # pragma: no cover - defensive
            store_ready = False

        if store_ready and resume_task_id:
            if store is TaskPersistence and not TaskPersistence.recovery_enabled():
                raise ValueError("Checkpoint recovery is disabled")
            stored_task = store.get_task(resume_task_id, user_id=user_id)
            if stored_task is None:
                raise LookupError("Agent task not found")
            if stored_task.status not in RECOVERABLE_TASK_STATUSES:
                raise ValueError(
                    "Agent task cannot be resumed from status "
                    f"'{stored_task.status}'"
                )
            latest = store.latest_checkpoint(stored_task)
            if latest is not None:
                state = dict(latest.state or {})
                resumed = True
                resumed_from_checkpoint = latest.sequence
                replay_state = state
                stored_plan = plan_from_dict(state.get("current_plan"))
                if stored_plan is not None and not stored_plan.is_empty:
                    current_plan = stored_plan
                loop_id = str(
                    state.get("loop_id") or stored_task.loop_id or loop_id
                )
                iterations = [
                    item
                    for item in (
                        iteration_from_dict(raw, observer=self.observer)
                        for raw in (state.get("iterations") or [])
                    )
                    if item is not None
                ]
                all_outcomes = [
                    item
                    for item in (
                        outcome_from_dict(raw)
                        for raw in (state.get("outcomes") or [])
                    )
                    if item is not None
                ]
                if not all_outcomes and iterations:
                    all_outcomes = [
                        outcome
                        for iteration in iterations
                        for outcome in iteration.outcomes
                    ]
                executed_signatures = {
                    str(item)
                    for item in (state.get("executed_signatures") or [])
                }
                # Recorded outcomes are never re-executed on recovery.
                # Skipped steps are tracked separately so a crash
                # mid-iteration cannot duplicate skip outcomes while a
                # replanner can still retry them with a new plan.
                for outcome in all_outcomes:
                    signatures = [_step_signature(outcome.step)]
                    if outcome.resolved_arguments is not None:
                        signatures.append(
                            _step_signature(
                                outcome.step, outcome.resolved_arguments
                            )
                        )
                    if outcome.status == "skipped":
                        recorded_skipped_signatures.update(signatures)
                    else:
                        executed_signatures.update(signatures)
                    status_by_step[outcome.step.id] = outcome.status
                for key, value in (state.get("status_by_step") or {}).items():
                    status_by_step.setdefault(str(key), str(value))
                last_reflection = reflection_from_dict(
                    state.get("last_reflection")
                )
                if last_reflection is None and iterations:
                    last_reflection = iterations[-1].reflection
                replans = _as_int(state.get("replans"), 0)
                tool_calls_used = _as_int(state.get("tool_calls_used"), 0)
                if not tool_calls_used:
                    tool_calls_used = sum(
                        1
                        for outcome in all_outcomes
                        if outcome.status in ("success", "failed")
                    )
                no_progress_iterations = _as_int(
                    state.get("no_progress_iterations"), 0
                )
                base_duration_ms = _as_int(state.get("duration_ms"), 0)
                checkpoint_count = _as_int(
                    getattr(stored_task, "checkpoint_count", 0), 0
                )
                # A resumed invocation receives a fresh run budget while
                # lifetime counters and duplicate-call signatures persist.
                run_iteration_offset = len(iterations)
                run_tool_call_offset = tool_calls_used
                run_replan_offset = replans
                store.update_task(
                    stored_task,
                    status=TASK_RUNNING,
                    details={
                        "resumed": True,
                        "resume_count": _as_int(
                            (stored_task.details or {}).get("resume_count"), 0
                        )
                        + 1,
                        "resumed_from_checkpoint": resumed_from_checkpoint,
                        "loop_id": loop_id,
                    },
                )
        elif store_ready and task_id:
            stored_task = store.get_task(task_id, user_id=user_id)
            if stored_task is not None:
                checkpoint_count = _as_int(
                    getattr(stored_task, "checkpoint_count", 0), 0
                )
                store.update_task(
                    stored_task,
                    status=TASK_RUNNING,
                    details={"loop_id": loop_id},
                )
        elif store_ready:
            stored_task = store.create_task(
                user_id=user_id,
                conversation_id=conversation_id,
                loop_id=loop_id,
                message=message,
                plan=current_plan,
                status=TASK_RUNNING,
            )
            if stored_task is not None:
                checkpoint_count = _as_int(
                    getattr(stored_task, "checkpoint_count", 0), 0
                )

        if stored_task is not None and resumed:
            loop_id = str(getattr(stored_task, "loop_id", None) or loop_id)

        def elapsed_ms() -> int:
            return (
                int((time.perf_counter() - started) * 1000)
                + base_duration_ms
            )

        def build_state(
            *,
            loop_status: Optional[str] = None,
            stop_reason: Optional[str] = None,
            extra: Optional[Mapping[str, Any]] = None,
        ) -> Dict[str, Any]:
            state: Dict[str, Any] = {
                "version": 1,
                "loop_id": loop_id,
                "task_id": getattr(stored_task, "id", None),
                "user_id": user_id,
                "conversation_id": conversation_id,
                "message": message,
                "current_plan": plan_to_dict(current_plan),
                "iterations": [
                    iteration.to_dict() for iteration in iterations
                ],
                "outcomes": [outcome.to_dict() for outcome in all_outcomes],
                "executed_signatures": sorted(executed_signatures),
                "status_by_step": dict(status_by_step),
                "last_reflection": (
                    last_reflection.to_dict() if last_reflection else None
                ),
                "replans": replans,
                "tool_calls_used": tool_calls_used,
                "no_progress_iterations": no_progress_iterations,
                "duration_ms": elapsed_ms(),
            }
            if replay_state:
                for key in ("decision", "route", "strategy"):
                    if key in replay_state and key not in state:
                        state[key] = replay_state[key]
            if loop_status is not None:
                state["loop_status"] = loop_status
            if stop_reason is not None:
                state["stop_reason"] = stop_reason
            if extra:
                state.update(extra)
            return json_safe(state)

        def save_checkpoint(
            phase: str,
            *,
            status: Optional[str] = TASK_RUNNING,
            step_id: Optional[str] = None,
            summary: Optional[str] = None,
            extra: Optional[Mapping[str, Any]] = None,
        ) -> None:
            nonlocal checkpoint_count
            if stored_task is None:
                return
            try:
                checkpoint = store.save_checkpoint(
                    stored_task,
                    build_state(extra=extra),
                    phase=phase,
                    status=status,
                    step_id=step_id,
                    summary=summary,
                )
            except TypeError:
                # Custom test stores may accept a reduced signature.
                try:
                    checkpoint = store.save_checkpoint(
                        stored_task,
                        build_state(extra=extra),
                        phase=phase,
                        status=status,
                    )
                except Exception:  # pragma: no cover - defensive
                    checkpoint = None
            except Exception:  # pragma: no cover - defensive
                checkpoint = None
            if checkpoint is not None:
                checkpoint_count = max(
                    checkpoint_count,
                    _as_int(getattr(stored_task, "checkpoint_count", 0), 0)
                    or checkpoint_count + 1,
                )

        def record_outcome(outcome: StepOutcome) -> bool:
            nonlocal tool_calls_used
            if id(outcome) in recorded_outcome_ids:
                return False
            recorded_outcome_ids.add(id(outcome))
            all_outcomes.append(outcome)
            status_by_step[outcome.step.id] = outcome.status
            signatures = [_step_signature(outcome.step)]
            if outcome.resolved_arguments is not None:
                signatures.append(
                    _step_signature(outcome.step, outcome.resolved_arguments)
                )
            if outcome.status == "skipped":
                recorded_skipped_signatures.update(signatures)
            elif outcome.status in ("success", "failed"):
                executed_signatures.update(signatures)
                tool_calls_used += 1
            return True

        def emit_iteration(iteration: LoopIteration) -> None:
            save_checkpoint(
                "iteration_completed",
                status=TASK_RUNNING,
                summary=(
                    f"iteration {iteration.iteration} "
                    f"{iteration.status}/{iteration.action}"
                ),
            )
            safe_emit("loop_iteration", iteration.to_dict())

        def finalize(
            status: LoopStatus,
            stop_reason: str,
            reflection: Optional[Reflection] = None,
        ) -> ExecutionLoopResult:
            nonlocal last_reflection, checkpoint_count
            if reflection is not None:
                last_reflection = reflection
            result = ExecutionLoopResult(
                loop_id=loop_id,
                status=status,
                iterations=list(iterations),
                outcomes=list(all_outcomes),
                reflection=reflection or last_reflection,
                final_plan=current_plan,
                stop_reason=stop_reason,
                replans=replans,
                tool_call_count=tool_calls_used,
                duration_ms=elapsed_ms(),
                task_id=getattr(stored_task, "id", None),
                checkpoint_count=checkpoint_count,
                resumed=resumed,
                resumed_from_checkpoint=resumed_from_checkpoint,
            )
            if stored_task is not None:
                task_status = loop_status_to_task_status(
                    status, managed_by_orchestrator=defer_completion
                )
                save_checkpoint(
                    "finalized",
                    status=task_status,
                    summary=f"finalized {status.value}: {stop_reason}",
                    extra={
                        "loop_status": status.value,
                        "stop_reason": stop_reason,
                        "task_status": task_status,
                    },
                )
                try:
                    store.update_task(
                        stored_task,
                        status=task_status,
                        result=result.to_dict(),
                        details={
                            "loop_id": loop_id,
                            "loop_status": status.value,
                            "stop_reason": stop_reason,
                            "checkpoint_count": checkpoint_count,
                        },
                        error_message=(
                            stop_reason
                            if task_status in (TASK_FAILED, TASK_INTERRUPTED)
                            else None
                        ),
                    )
                    checkpoint_count = max(
                        checkpoint_count,
                        _as_int(
                            getattr(stored_task, "checkpoint_count", 0), 0
                        ),
                    )
                    result.checkpoint_count = checkpoint_count
                except Exception:  # pragma: no cover - defensive
                    pass
            safe_emit("loop_end", result.to_dict())
            return result

        if stored_task is not None:
            if resumed:
                save_checkpoint(
                    "resumed",
                    status=TASK_RUNNING,
                    summary=(
                        "resumed from checkpoint "
                        f"{resumed_from_checkpoint}"
                    ),
                    extra={
                        "resumed": True,
                        "resumed_from_checkpoint": resumed_from_checkpoint,
                    },
                )
            else:
                save_checkpoint(
                    "planned",
                    status=TASK_RUNNING,
                    summary=f"planned {len(current_plan.steps)} step(s)",
                )

        if resumed and emit_resume_event:
            safe_emit(
                "task_resumed",
                {
                    "task_id": getattr(stored_task, "id", None),
                    "loop_id": loop_id,
                    "resumed_from_checkpoint": resumed_from_checkpoint,
                    "checkpoint_count": checkpoint_count,
                    "plan_id": current_plan.plan_id,
                    "remaining_steps": len(current_plan.steps)
                    - len({outcome.step.id for outcome in all_outcomes}),
                },
            )

        safe_emit(
            "loop_start",
            {
                "loop_id": loop_id,
                "task_id": getattr(stored_task, "id", None),
                "resumed": resumed,
                "resumed_from_checkpoint": resumed_from_checkpoint,
                "plan_id": current_plan.plan_id,
                "intent": current_plan.intent,
                "tool_names": list(current_plan.tool_names),
                "chain": build_chain_summary(
                    current_plan.plan_id,
                    build_chain_links(current_plan),
                ),
                "max_iterations": cfg.max_iterations,
                "max_tool_calls": cfg.max_tool_calls,
                "max_replans": cfg.max_replans,
                "time_budget_ms": cfg.time_budget_ms,
            },
        )

        if current_plan.is_empty:
            reflection = Reflection(
                verdict="complete",
                reason="No tool steps were planned.",
            )
            return finalize(
                LoopStatus.COMPLETED,
                reflection.reason,
                reflection=reflection,
            )

        while True:
            if cancel is not None:
                try:
                    cancelled = bool(cancel())
                except Exception:  # pragma: no cover - defensive callback
                    cancelled = False
                if cancelled:
                    return finalize(
                        LoopStatus.CANCELLED, "Execution was cancelled."
                    )

            if (
                len(iterations) - run_iteration_offset
                >= cfg.max_iterations
            ):
                return finalize(
                    LoopStatus.MAX_ITERATIONS,
                    (
                        "Reached the maximum number of loop iterations "
                        f"({cfg.max_iterations})."
                    ),
                )

            if (
                cfg.time_budget_ms is not None
                and elapsed_ms() >= cfg.time_budget_ms
            ):
                return finalize(
                    LoopStatus.TIME_BUDGET_EXCEEDED,
                    (
                        "Exceeded the execution time budget "
                        f"({cfg.time_budget_ms} ms)."
                    ),
                )

            if (
                tool_calls_used - run_tool_call_offset
                >= cfg.max_tool_calls
            ):
                return finalize(
                    LoopStatus.MAX_TOOL_CALLS,
                    (
                        "Reached the maximum number of tool calls "
                        f"({cfg.max_tool_calls})."
                    ),
                )

            iteration_number = len(iterations) + 1
            iteration_started = time.perf_counter()
            iteration_id = f"{loop_id}_it{iteration_number}"

            pending_plan, blocked_outcomes = self._prepare_pending(
                current_plan,
                executed_signatures | recorded_skipped_signatures,
                status_by_step,
                loop_id,
            )

            for blocked_outcome in blocked_outcomes:
                self._emit_skipped(safe_emit, blocked_outcome)
                record_outcome(blocked_outcome)
                save_checkpoint(
                    "step_completed",
                    status=TASK_RUNNING,
                    step_id=blocked_outcome.step.id,
                    summary=(
                        f"step {blocked_outcome.step.id} "
                        f"{blocked_outcome.status}"
                    ),
                )

            remaining_budget = max(
                0,
                cfg.max_tool_calls
                - (tool_calls_used - run_tool_call_offset),
            )
            budget_truncated = False
            deferred_steps: List[PlanStep] = []
            if len(pending_plan.steps) > remaining_budget:
                budget_truncated = True
                deferred_steps = pending_plan.steps[remaining_budget:]
                pending_plan = ExecutionPlan(
                    plan_id=pending_plan.plan_id,
                    intent=pending_plan.intent,
                    reasoning=pending_plan.reasoning,
                    source=pending_plan.source,
                    steps=pending_plan.steps[:remaining_budget],
                )

            iteration_outcomes: List[StepOutcome] = list(blocked_outcomes)

            def on_step_complete(outcome, _partial_outcomes, _statuses):
                if record_outcome(outcome):
                    save_checkpoint(
                        "step_completed",
                        status=TASK_RUNNING,
                        step_id=outcome.step.id,
                        summary=(
                            f"step {outcome.step.id} {outcome.status}"
                        ),
                    )

            executed_outcomes: List[StepOutcome] = []
            if pending_plan.steps:
                exec_kwargs: Dict[str, Any] = {
                    "user_id": user_id,
                    "conversation_id": conversation_id,
                    "emit": safe_emit,
                    "prior_outcomes": list(all_outcomes),
                    "on_step_complete": on_step_complete,
                }
                if resumed:
                    # Plans loaded from checkpoints are re-validated against
                    # the registry and confirmation gate before execution.
                    exec_kwargs["validate_steps"] = True
                optional_exec_kwargs = (
                    "validate_steps",
                    "on_step_complete",
                    "prior_outcomes",
                )
                while True:
                    try:
                        executed_outcomes = self.executor.execute(
                            pending_plan, **exec_kwargs
                        )
                        break
                    except TypeError as exc:
                        message = str(exc)
                        removed = next(
                            (
                                name
                                for name in optional_exec_kwargs
                                if name in message and name in exec_kwargs
                            ),
                            None,
                        )
                        if removed is None:
                            raise
                        exec_kwargs.pop(removed, None)
                iteration_outcomes.extend(executed_outcomes)
                for outcome in executed_outcomes:
                    if record_outcome(outcome):
                        save_checkpoint(
                            "step_completed",
                            status=TASK_RUNNING,
                            step_id=outcome.step.id,
                            summary=(
                                f"step {outcome.step.id} {outcome.status}"
                            ),
                        )

            # Nothing executable and nothing newly skipped means there is no
            # further progress to make in this iteration.
            if not iteration_outcomes:
                if last_reflection is not None:
                    if last_reflection.verdict == "abort":
                        return finalize(
                            LoopStatus.ABORTED,
                            last_reflection.reason or "Execution aborted.",
                            reflection=last_reflection,
                        )
                    if last_reflection.verdict == "complete":
                        return finalize(
                            LoopStatus.COMPLETED,
                            last_reflection.reason or "Execution complete.",
                            reflection=last_reflection,
                        )
                return finalize(
                    LoopStatus.STALLED,
                    "No new executable steps remained.",
                    reflection=last_reflection,
                )

            observation_batch = self.observer.observe(iteration_outcomes)
            safe_emit(
                "observation",
                {
                    "loop_id": loop_id,
                    "iteration": iteration_number,
                    "iteration_id": iteration_id,
                    "plan_id": current_plan.plan_id,
                    **observation_batch.to_dict(),
                },
            )
            reflection = self._reflect(
                reflector or self.reflector,
                iteration_outcomes,
                message,
                observations=observation_batch,
                iteration=iteration_number,
            )
            last_reflection = reflection
            action, reason = self._decide_action(
                reflection,
                replanner is not None or self.replanner is not None,
            )

            if budget_truncated:
                action = LoopAction.STOP
                reason = (
                    "Tool call budget reached with "
                    f"{len(deferred_steps)} step(s) deferred."
                )

            iteration = LoopIteration(
                iteration_id=iteration_id,
                iteration=iteration_number,
                plan_id=current_plan.plan_id,
                outcomes=iteration_outcomes,
                observations=observation_batch,
                reflection=reflection,
                action=action.value,
                reason=reason,
                status="completed",
                duration_ms=int(
                    (time.perf_counter() - iteration_started) * 1000
                ),
            )
            iterations.append(iteration)

            had_success = any(
                outcome.succeeded for outcome in iteration_outcomes
            )
            if had_success:
                no_progress_iterations = 0
            else:
                no_progress_iterations += 1

            if action == LoopAction.COMPLETE:
                iteration.status = "completed"
                emit_iteration(iteration)
                return finalize(
                    LoopStatus.COMPLETED,
                    reflection.reason or "Execution completed.",
                    reflection=reflection,
                )

            if action == LoopAction.STOP:
                iteration.status = "stopped"
                iteration.duration_ms = int(
                    (time.perf_counter() - iteration_started) * 1000
                )
                emit_iteration(iteration)
                return finalize(
                    LoopStatus.MAX_TOOL_CALLS, reason, reflection=reflection
                )

            if action == LoopAction.ABORT:
                if (
                    replan_allowed_on_failure
                    and (replanner is not None or self.replanner is not None)
                ):
                    action = LoopAction.REPLAN
                    reason = (
                        f"{reason} Asking the replanner for an alternative."
                    )
                else:
                    iteration.action = LoopAction.ABORT.value
                    iteration.reason = reason
                    iteration.status = "aborted"
                    iteration.duration_ms = int(
                        (time.perf_counter() - iteration_started) * 1000
                    )
                    emit_iteration(iteration)
                    return finalize(
                        LoopStatus.ABORTED,
                        reflection.reason or reason,
                        reflection=reflection,
                    )

            if action == LoopAction.CONTINUE:
                # Nothing else remains in the current plan; continuation
                # requires a replanner.
                if replanner is not None or self.replanner is not None:
                    action = LoopAction.REPLAN
                else:
                    iteration.action = LoopAction.CONTINUE.value
                    iteration.reason = reason
                    iteration.status = "stopped"
                    iteration.duration_ms = int(
                        (time.perf_counter() - iteration_started) * 1000
                    )
                    emit_iteration(iteration)
                    return finalize(
                        LoopStatus.ABORTED,
                        (
                            "Reflection requested continuation but no "
                            "replanner is configured."
                        ),
                        reflection=reflection,
                    )

            # Replan path.
            if replanner is None and self.replanner is None:
                iteration.action = LoopAction.ABORT.value
                iteration.reason = reason
                iteration.status = "aborted"
                iteration.duration_ms = int(
                    (time.perf_counter() - iteration_started) * 1000
                )
                emit_iteration(iteration)
                return finalize(
                    LoopStatus.ABORTED,
                    reflection.reason or reason,
                    reflection=reflection,
                )

            if (
                len(iterations) - run_iteration_offset
                >= cfg.max_iterations
            ):
                iteration.action = LoopAction.REPLAN.value
                iteration.reason = reason
                iteration.status = "stopped"
                iteration.duration_ms = int(
                    (time.perf_counter() - iteration_started) * 1000
                )
                emit_iteration(iteration)
                return finalize(
                    LoopStatus.MAX_ITERATIONS,
                    (
                        "Reached the maximum number of loop iterations "
                        f"({cfg.max_iterations})."
                    ),
                    reflection=reflection,
                )

            iteration.action = LoopAction.REPLAN.value
            iteration.reason = reason

            if no_progress_iterations >= cfg.stall_limit:
                iteration.status = "stalled"
                iteration.duration_ms = int(
                    (time.perf_counter() - iteration_started) * 1000
                )
                emit_iteration(iteration)
                return finalize(
                    LoopStatus.STALLED,
                    (
                        "Stopped after "
                        f"{no_progress_iterations} iteration(s) without a "
                        "successful tool result."
                    ),
                    reflection=reflection,
                )

            if replans - run_replan_offset >= cfg.max_replans:
                iteration.status = "aborted"
                iteration.duration_ms = int(
                    (time.perf_counter() - iteration_started) * 1000
                )
                emit_iteration(iteration)
                return finalize(
                    LoopStatus.MAX_REPLANS,
                    (
                        f"Replan limit reached ({cfg.max_replans}); "
                        f"{reason}"
                    ),
                    reflection=reflection,
                )

            if (
                tool_calls_used - run_tool_call_offset
                >= cfg.max_tool_calls
            ):
                iteration.status = "stopped"
                iteration.duration_ms = int(
                    (time.perf_counter() - iteration_started) * 1000
                )
                emit_iteration(iteration)
                return finalize(
                    LoopStatus.MAX_TOOL_CALLS,
                    (
                        "Reached the maximum number of tool calls "
                        f"({cfg.max_tool_calls}) before replanning."
                    ),
                    reflection=reflection,
                )

            replan_request = ReplanRequest(
                loop_id=loop_id,
                iteration=iteration_number,
                message=message,
                plan=current_plan,
                outcomes=list(all_outcomes),
                last_outcomes=list(iteration_outcomes),
                reflection=reflection,
                tool_calls_used=tool_calls_used,
                replans_used=replans,
            )
            replanner_fn = replanner or self.replanner
            try:
                new_plan = replanner_fn(replan_request)
            except Exception as exc:
                iteration.status = "failed"
                iteration.duration_ms = int(
                    (time.perf_counter() - iteration_started) * 1000
                )
                emit_iteration(iteration)
                return finalize(
                    LoopStatus.FAILED,
                    f"Replanning failed: {exc}",
                    reflection=reflection,
                )

            new_plan = self._coerce_plan(new_plan)
            if new_plan is None or new_plan.is_empty:
                iteration.status = "aborted"
                iteration.duration_ms = int(
                    (time.perf_counter() - iteration_started) * 1000
                )
                emit_iteration(iteration)
                return finalize(
                    LoopStatus.ABORTED,
                    "Replanner did not produce a follow-up plan.",
                    reflection=reflection,
                )

            if not self._has_new_steps(new_plan, executed_signatures):
                iteration.status = "stalled"
                iteration.duration_ms = int(
                    (time.perf_counter() - iteration_started) * 1000
                )
                emit_iteration(iteration)
                return finalize(
                    LoopStatus.STALLED,
                    "Replanner did not provide any new executable steps.",
                    reflection=reflection,
                )

            replans += 1
            iteration.replanned = True
            iteration.next_plan_id = new_plan.plan_id
            iteration.status = "replanned"
            iteration.duration_ms = int(
                (time.perf_counter() - iteration_started) * 1000
            )
            emit_iteration(iteration)
            safe_emit(
                "loop_replan",
                {
                    "loop_id": loop_id,
                    "iteration": iteration_number,
                    "replan": replans,
                    "reason": reason,
                    "previous_plan_id": current_plan.plan_id,
                    "plan": new_plan.to_dict(),
                    "chain": build_chain_summary(
                        new_plan.plan_id, build_chain_links(new_plan)
                    ),
                    "task_count": new_plan.task_count,
                    "source": new_plan.source,
                },
            )
            current_plan = new_plan
            recorded_skipped_signatures.clear()
            save_checkpoint(
                "replanned",
                status=TASK_RUNNING,
                summary=(
                    f"replanned to {new_plan.plan_id} "
                    f"({replan_request.iteration})"
                ),
                extra={"replan_count": replans},
            )

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    @staticmethod
    def _coerce_plan(value: Any) -> Optional[ExecutionPlan]:
        if value is None:
            return None
        if isinstance(value, ExecutionPlan):
            return value
        if isinstance(value, dict):
            try:
                return ExecutionPlan(
                    plan_id=str(
                        value.get("plan_id")
                        or f"plan_{uuid.uuid4().hex[:8]}"
                    ),
                    intent=str(value.get("intent") or "general"),
                    reasoning=str(value.get("reasoning") or ""),
                    source=str(value.get("source") or "model"),
                    steps=[
                        PlanStep(
                            id=str(step["id"]),
                            tool=str(step["tool"]),
                            arguments=dict(step.get("arguments") or {}),
                            description=str(
                                step.get("description") or ""
                            ),
                            optional=bool(step.get("optional", False)),
                            depends_on=list(
                                step.get("depends_on") or []
                            ),
                            max_retries=int(
                                step.get("max_retries") or 0
                            ),
                        )
                        for step in (value.get("steps") or [])
                    ],
                )
            except Exception:
                return None
        return None

    def _prepare_pending(
        self,
        current_plan: ExecutionPlan,
        executed_signatures: Iterable[str],
        status_by_step: Dict[str, str],
        loop_id: str,
    ) -> Tuple[ExecutionPlan, List[StepOutcome]]:
        """Select not-yet-run steps and pre-skip ones with failed deps."""

        executed = set(executed_signatures)
        remaining: List[PlanStep] = []
        seen_ids: set = set()
        for step in current_plan.steps:
            if _step_signature(step) in executed:
                continue
            if step.id in seen_ids:
                continue
            seen_ids.add(step.id)
            remaining.append(step)

        blocked_ids: set = set()
        blocked_by: Dict[str, str] = {}
        changed = True
        while changed:
            changed = False
            remaining_ids = {step.id for step in remaining if step.id not in blocked_ids}
            for step in remaining:
                if step.id in blocked_ids:
                    continue
                blockers: List[str] = []
                for dependency in step.depends_on:
                    if dependency == step.id:
                        blockers.append(dependency)
                    elif dependency in blocked_ids:
                        blockers.append(dependency)
                    elif dependency in remaining_ids:
                        continue
                    elif status_by_step.get(dependency) == "success":
                        continue
                    else:
                        blockers.append(dependency)
                if blockers:
                    blocked_ids.add(step.id)
                    blocked_by[step.id] = blockers[0]
                    changed = True

        pending_steps: List[PlanStep] = []
        blocked_outcomes: List[StepOutcome] = []
        pending_ids = {
            step.id for step in remaining if step.id not in blocked_ids
        }
        for step in remaining:
            if step.id in blocked_ids:
                blocker = blocked_by.get(step.id, "unknown")
                blocked_outcomes.append(
                    StepOutcome(
                        step=step,
                        status="skipped",
                        error=(
                            "Skipped because a required earlier step "
                            f"({blocker}) did not succeed."
                        ),
                    )
                )
                continue
            # External dependencies were already verified as successful.
            dependencies = [
                dep for dep in step.depends_on if dep in pending_ids
            ]
            pending_steps.append(
                replace(step, depends_on=dependencies)
            )

        pending_plan = ExecutionPlan(
            plan_id=current_plan.plan_id,
            intent=current_plan.intent,
            reasoning=current_plan.reasoning,
            source=current_plan.source,
            steps=pending_steps,
        )
        return pending_plan, blocked_outcomes

    @staticmethod
    def _has_new_steps(
        plan: ExecutionPlan, executed_signatures: Iterable[str]
    ) -> bool:
        executed = set(executed_signatures)
        return any(
            _step_signature(step) not in executed
            for step in plan.steps
        )

    @staticmethod
    def _emit_skipped(emit: EmitFn, outcome: StepOutcome) -> None:
        emit(
            "tool_result",
            {
                "tool_name": outcome.step.tool,
                "arguments": outcome.step.arguments,
                "status": "skipped",
                "step_id": outcome.step.id,
                "optional": outcome.step.optional,
                "message": outcome.error,
            },
        )

    def _reflect(
        self,
        reflector: Optional[ReflectorFn],
        outcomes: Sequence[StepOutcome],
        message: str,
        *,
        observations: Optional[ObservationBatch] = None,
        iteration: int = 0,
    ) -> Reflection:
        reflect_fn = reflector
        if reflect_fn is None:
            return self.reflection_engine.reflect(
                outcomes,
                message,
                observations=observations,
                iteration=iteration,
            )
        try:
            reflection = reflect_fn(list(outcomes), message)
        except TypeError:
            reflection = reflect_fn(list(outcomes))
        if isinstance(reflection, Reflection):
            return reflection
        if isinstance(reflection, dict):
            return Reflection(
                verdict=str(reflection.get("verdict") or "complete"),
                reason=str(reflection.get("reason") or ""),
            )
        if isinstance(reflection, str):
            return Reflection(verdict=reflection)
        return self._default_reflection(outcomes)

    @staticmethod
    def _default_reflection(
        outcomes: Sequence[StepOutcome],
    ) -> Reflection:
        if not outcomes:
            return Reflection(
                verdict="complete",
                reason="No tool steps were planned.",
            )
        successes = [item for item in outcomes if item.succeeded]
        failures = [item for item in outcomes if not item.succeeded]
        required_failures = [
            item for item in failures if not item.step.optional
        ]
        optional_failures = [
            item for item in failures if item.step.optional
        ]
        if successes and not failures:
            return Reflection(
                verdict="complete",
                reason=f"All {len(successes)} tool step(s) succeeded.",
            )
        if not required_failures:
            return Reflection(
                verdict="complete",
                reason=(
                    "All required tool steps succeeded"
                    + (
                        f"; {len(optional_failures)} optional step(s) failed."
                        if optional_failures
                        else "."
                    )
                ),
            )
        if successes:
            return Reflection(
                verdict="complete",
                reason=(
                    f"{len(successes)} of {len(outcomes)} tool step(s) "
                    "succeeded; answering with partial results."
                ),
            )
        return Reflection(
            verdict="abort",
            reason="All planned tool steps failed.",
        )

    @staticmethod
    def _decide_action(
        reflection: Reflection,
        has_replanner: bool = False,
    ) -> Tuple[LoopAction, str]:
        verdict = (reflection.verdict or "complete").strip().lower()
        reason = reflection.reason or ""
        if verdict in ("complete", "done", "success", "answer", "answered"):
            return LoopAction.COMPLETE, reason
        if verdict in ("continue", "retry", "more", "incomplete"):
            if has_replanner:
                return LoopAction.REPLAN, reason
            return LoopAction.CONTINUE, reason
        if verdict in ("replan", "replan_required", "replanning"):
            return LoopAction.REPLAN, reason
        if verdict in ("abort", "stop", "failed", "fail", "error"):
            return LoopAction.ABORT, reason
        return LoopAction.COMPLETE, reason


# Convenience aliases used by integrations and older drafts.
ExecutionLoop = AgentExecutionLoop
LoopConfig = ExecutionLoopConfig
ExecutionResult = ExecutionLoopResult

__all__ = [
    "AgentExecutionLoop",
    "ExecutionLoop",
    "ExecutionLoopConfig",
    "ExecutionLoopResult",
    "ExecutionResult",
    "LoopAction",
    "LoopConfig",
    "LoopDecision",
    "LoopIteration",
    "LoopStatus",
    "ReplanRequest",
]
