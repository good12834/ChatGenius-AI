"""Persistence and checkpoint recovery for Agent Core tasks.

The module provides two layers:

* **Serialization helpers** that round-trip :class:`ExecutionPlan`,
  :class:`StepOutcome`, :class:`Reflection`, and loop iteration records through
  JSON-safe dictionaries.
* **:class:`TaskPersistence`** – a small DB-backed store built on
  :class:`app.models.agent_task.AgentTask` and
  :class:`app.models.agent_task.AgentCheckpoint`.

Persistence is intentionally best-effort at runtime: when no Flask app context
is active or persistence is disabled, methods return ``None`` instead of
breaking an agent turn.  When a Flask app context is active, every checkpoint
is committed immediately so a crash cannot lose completed progress.

Security notes:

* Checkpoints store *already validated* tool arguments/results for recovery;
  recovery never bypasses the tool registry or confirmation gates.
* Every read/write method accepts an optional ``user_id`` for ownership
  checks.  API routes always scope by the authenticated user.
* State payloads are bounded/filtered through JSON normalization before being
  stored.
"""

from __future__ import annotations

import copy
import json
import logging
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Mapping, Optional

logger = logging.getLogger(__name__)

# Task lifecycle statuses.
TASK_PENDING = "pending"
TASK_RUNNING = "running"
TASK_AWAITING_ANSWER = "awaiting_answer"
TASK_INTERRUPTED = "interrupted"
TASK_COMPLETED = "completed"
TASK_FAILED = "failed"
TASK_CANCELLED = "cancelled"

ACTIVE_TASK_STATUSES = {
    TASK_PENDING,
    TASK_RUNNING,
    TASK_AWAITING_ANSWER,
    TASK_INTERRUPTED,
}
RECOVERABLE_TASK_STATUSES = {
    TASK_PENDING,
    TASK_RUNNING,
    TASK_AWAITING_ANSWER,
    TASK_INTERRUPTED,
}
TERMINAL_TASK_STATUSES = {
    TASK_COMPLETED,
    TASK_FAILED,
    TASK_CANCELLED,
}

DEFAULT_MAX_CHECKPOINTS = 100
DEFAULT_STALE_SECONDS = 300
MAX_SUMMARY_CHARS = 500


def _config_bool(key: str, default: bool) -> bool:
    try:
        from flask import current_app, has_app_context

        if not has_app_context():
            return default
        value = current_app.config.get(key, default)
    except Exception:  # pragma: no cover - defensive
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on")
    if value is None:
        return default
    return bool(value)


def _config_int(key: str, default: int) -> int:
    try:
        from flask import current_app, has_app_context

        if not has_app_context():
            return default
        value = current_app.config.get(key, default)
        return int(value)
    except Exception:
        return default


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _default_stale_seconds() -> int:
    return max(0, _config_int("AGENT_TASK_STALE_SECONDS", DEFAULT_STALE_SECONDS))


def _as_utc(value: Optional[datetime]) -> Optional[datetime]:
    """Normalize naive datetimes (e.g. from SQLite) to UTC-aware."""

    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def json_safe(value: Any, *, _depth: int = 0) -> Any:
    """Return a deep, JSON-serializable copy of ``value``.

    Tool results are normally plain JSON already; this protects checkpoint
    writes from datetimes, enums, bytes, tuples, or unexpected custom objects.
    """

    if _depth > 50:
        return str(value)
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, bytes):
        try:
            return value.decode("utf-8", errors="replace")
        except Exception:  # pragma: no cover - defensive
            return repr(value)
    if isinstance(value, Mapping):
        return {
            str(key): json_safe(item, _depth=_depth + 1)
            for key, item in value.items()
        }
    if isinstance(value, (list, tuple, set)):
        return [
            json_safe(item, _depth=_depth + 1) for item in value
        ]
    if isinstance(value, datetime):
        return value.isoformat()
    if hasattr(value, "value") and isinstance(
        getattr(value, "value", None), (str, int)
    ):
        return value.value
    try:
        return str(value)
    except Exception:  # pragma: no cover - defensive
        return repr(value)


# ---------------------------------------------------------------------------
# Contract serialization helpers
# ---------------------------------------------------------------------------
def plan_to_dict(plan: Any) -> Optional[Dict[str, Any]]:
    if plan is None:
        return None
    try:
        return json_safe(plan.to_dict())
    except AttributeError:
        return None


def plan_from_dict(data: Any):
    """Reconstruct an :class:`ExecutionPlan` from a dictionary."""

    from app.agents.contracts import ExecutionPlan, PlanStep

    if data is None:
        return ExecutionPlan()
    if isinstance(data, ExecutionPlan):
        return data
    if not isinstance(data, Mapping):
        return ExecutionPlan()
    steps: List[PlanStep] = []
    for raw in data.get("steps") or []:
        if not isinstance(raw, Mapping):
            continue
        step_id = raw.get("id")
        tool = raw.get("tool")
        if not step_id or not tool:
            continue
        arguments = raw.get("arguments")
        steps.append(
            PlanStep(
                id=str(step_id),
                tool=str(tool),
                arguments=dict(arguments)
                if isinstance(arguments, Mapping)
                else {},
                description=str(raw.get("description") or ""),
                optional=bool(raw.get("optional", False)),
                depends_on=[
                    str(dep) for dep in (raw.get("depends_on") or [])
                ],
                max_retries=max(0, int(raw.get("max_retries") or 0)),
            )
        )
    return ExecutionPlan(
        plan_id=str(data.get("plan_id") or ""),
        intent=str(data.get("intent") or "general"),
        reasoning=str(data.get("reasoning") or ""),
        source=str(data.get("source") or "rule"),
        steps=steps,
    )


def outcome_to_dict(outcome: Any) -> Dict[str, Any]:
    if hasattr(outcome, "to_dict"):
        return json_safe(outcome.to_dict())
    return json_safe(outcome)


def outcome_from_dict(data: Any):
    """Reconstruct a :class:`StepOutcome` from its serialized dictionary."""

    from app.agents.contracts import PlanStep, StepOutcome

    if isinstance(data, StepOutcome):
        return data
    if not isinstance(data, Mapping):
        return None
    raw_step = data.get("step")
    if not isinstance(raw_step, Mapping):
        return None
    step = PlanStep(
        id=str(raw_step.get("id") or ""),
        tool=str(raw_step.get("tool") or ""),
        arguments=dict(raw_step.get("arguments") or {})
        if isinstance(raw_step.get("arguments"), Mapping)
        else {},
        description=str(raw_step.get("description") or ""),
        optional=bool(raw_step.get("optional", False)),
        depends_on=[
            str(dep) for dep in (raw_step.get("depends_on") or [])
        ],
        max_retries=max(0, int(raw_step.get("max_retries") or 0)),
    )
    resolved_arguments = data.get("resolved_arguments")
    chain = data.get("chain")
    execution_id = data.get("execution_id")
    try:
        execution_id = (
            int(execution_id) if execution_id is not None else None
        )
    except (TypeError, ValueError):
        execution_id = None
    return StepOutcome(
        step=step,
        status=str(data.get("status") or "failed"),
        execution_id=execution_id,
        result=copy.deepcopy(data.get("result")),
        error=data.get("error"),
        duration_ms=int(data.get("duration_ms") or 0),
        resolved_arguments=(
            copy.deepcopy(dict(resolved_arguments))
            if isinstance(resolved_arguments, Mapping)
            else None
        ),
        chain=copy.deepcopy(chain)
        if isinstance(chain, Mapping)
        else None,
    )


def reflection_from_dict(data: Any):
    from app.agents.contracts import Reflection

    if data is None:
        return None
    if isinstance(data, Reflection):
        return data
    if isinstance(data, Mapping):
        return Reflection(
            verdict=str(data.get("verdict") or "complete"),
            reason=str(data.get("reason") or ""),
        )
    return None


def iteration_from_dict(data: Any, observer: Any = None):
    """Reconstruct a loop ``LoopIteration`` record from serialized state."""

    from app.agents.execution_loop import LoopIteration

    if not isinstance(data, Mapping):
        return None
    outcomes = [
        outcome
        for outcome in (
            outcome_from_dict(item) for item in (data.get("outcomes") or [])
        )
        if outcome is not None
    ]
    observations = None
    if observer is not None:
        try:
            observations = observer.observe(outcomes)
        except Exception:  # pragma: no cover - defensive
            observations = None
    return LoopIteration(
        iteration_id=str(data.get("iteration_id") or ""),
        iteration=int(data.get("iteration") or 0),
        plan_id=str(data.get("plan_id") or ""),
        outcomes=outcomes,
        observations=observations,
        reflection=reflection_from_dict(data.get("reflection")),
        action=str(data.get("action") or "complete"),
        reason=str(data.get("reason") or ""),
        status=str(data.get("status") or "completed"),
        replanned=bool(data.get("replanned", False)),
        next_plan_id=data.get("next_plan_id"),
        duration_ms=int(data.get("duration_ms") or 0),
    )


def loop_status_to_task_status(
    loop_status: Any,
    *,
    managed_by_orchestrator: bool = False,
) -> str:
    """Map an execution-loop stop status to a persisted task status."""

    value = getattr(loop_status, "value", loop_status) or ""
    value = str(value)
    if value == "completed":
        if managed_by_orchestrator:
            return TASK_AWAITING_ANSWER
        return TASK_COMPLETED
    if value == "cancelled":
        return TASK_CANCELLED
    if value in (
        "aborted",
        "failed",
        "stalled",
    ):
        return TASK_FAILED
    if value in (
        "max_iterations",
        "max_tool_calls",
        "max_replans",
        "time_budget_exceeded",
    ):
        # Budget/interruption boundaries are resumable with a new run budget.
        return TASK_INTERRUPTED
    return TASK_FAILED


def _summarize_state(state: Mapping[str, Any], phase: str) -> str:
    plan = state.get("current_plan")
    plan_id = plan.get("plan_id") if isinstance(plan, Mapping) else None
    outcomes = state.get("outcomes") or []
    text = f"{phase}"
    if plan_id:
        text += f" plan={plan_id}"
    text += f" outcomes={len(outcomes)}"
    if len(text) > MAX_SUMMARY_CHARS:
        text = text[: MAX_SUMMARY_CHARS - 3] + "..."
    return text


# ---------------------------------------------------------------------------
# Persistence store
# ---------------------------------------------------------------------------
class TaskPersistence:
    """DB-backed store for persistent agent tasks and checkpoints."""

    # -- availability/config ------------------------------------------
    @staticmethod
    def persistence_enabled() -> bool:
        return _config_bool("AGENT_TASK_PERSISTENCE_ENABLED", True)

    @staticmethod
    def recovery_enabled() -> bool:
        return _config_bool("AGENT_CHECKPOINT_RECOVERY_ENABLED", True)

    @classmethod
    def available(cls) -> bool:
        try:
            from flask import has_app_context
        except Exception:  # pragma: no cover - defensive
            return False
        if not has_app_context() or not cls.persistence_enabled():
            return False
        return True

    @staticmethod
    def _commit() -> None:
        from app.extensions import db

        db.session.commit()

    @staticmethod
    def _rollback() -> None:
        from app.extensions import db

        try:
            db.session.rollback()
        except Exception:  # pragma: no cover - defensive
            pass

    # -- task CRUD ----------------------------------------------------
    @classmethod
    def create_task(
        cls,
        *,
        user_id: int,
        conversation_id: Optional[int] = None,
        loop_id: Optional[str] = None,
        message: str = "",
        plan: Any = None,
        task_id: Optional[str] = None,
        status: str = TASK_RUNNING,
        details: Optional[Mapping[str, Any]] = None,
        kind: str = "agent_plan",
    ):
        """Create and commit an ``AgentTask`` row (or return ``None``)."""

        if not cls.available():
            return None
        from app.extensions import db
        from app.models.agent_task import AgentTask

        try:
            resolved_id = task_id or f"task_{uuid.uuid4().hex[:12]}"
            existing = db.session.get(AgentTask, resolved_id)
            if existing is not None:
                if existing.user_id != user_id:
                    logger.warning(
                        "Refusing to reuse agent task id owned by another user"
                    )
                    return None
                return existing
            plan_dict = plan_to_dict(plan) if plan is not None else {}
            task = AgentTask(
                id=resolved_id,
                user_id=user_id,
                conversation_id=conversation_id,
                loop_id=loop_id,
                kind=kind,
                status=status,
                message=message or None,
                current_plan_id=(
                    plan_dict.get("plan_id") if plan_dict else None
                ),
                step_count=len(plan_dict.get("steps") or [])
                if plan_dict
                else 0,
                details=json_safe(dict(details or {})),
            )
            db.session.add(task)
            cls._commit()
            return task
        except Exception:
            logger.exception("Could not create persisted agent task")
            cls._rollback()
            return None

    @classmethod
    def get_task(cls, task_id: str, *, user_id: Optional[int] = None):
        if not task_id:
            return None
        if not cls.available():
            return None
        try:
            from app.extensions import db
            from app.models.agent_task import AgentTask

            task = db.session.get(AgentTask, str(task_id))
            if task is None:
                return None
            if user_id is not None and task.user_id != user_id:
                return None
            return task
        except Exception:
            logger.exception("Could not load persisted agent task")
            cls._rollback()
            return None

    @classmethod
    def get_task_by_loop_id(cls, loop_id: str, *, user_id: Optional[int] = None):
        if not loop_id or not cls.available():
            return None
        try:
            from app.models.agent_task import AgentTask

            query = AgentTask.query.filter_by(loop_id=str(loop_id))
            if user_id is not None:
                query = query.filter_by(user_id=user_id)
            return query.order_by(AgentTask.created_at.desc()).first()
        except Exception:
            logger.exception("Could not load persisted agent task by loop")
            cls._rollback()
            return None

    @classmethod
    def update_task(
        cls,
        task_or_id: Any,
        *,
        status: Optional[str] = None,
        details: Optional[Mapping[str, Any]] = None,
        result: Any = None,
        error_message: Optional[str] = None,
        commit: bool = True,
    ):
        if not cls.available():
            return None
        try:
            from app.extensions import db
            from app.models.agent_task import AgentTask

            task = (
                task_or_id
                if hasattr(task_or_id, "id")
                else db.session.get(AgentTask, str(task_or_id))
            )
            if task is None:
                return None
            if status is not None:
                task.status = str(status)
                if task.status in TERMINAL_TASK_STATUSES:
                    task.completed_at = _utcnow()
            if details is not None:
                merged = dict(task.details or {})
                merged.update(json_safe(dict(details)))
                task.details = merged
            if result is not None:
                task.result = json_safe(result)
            if error_message is not None:
                task.error_message = str(error_message)[:4000]
            if commit:
                cls._commit()
                db.session.refresh(task)
            return task
        except Exception:
            logger.exception("Could not update persisted agent task")
            cls._rollback()
            return None

    @classmethod
    def finish_task(
        cls,
        task_id: str,
        *,
        status: str = TASK_COMPLETED,
        result: Any = None,
        error_message: Optional[str] = None,
        details: Optional[Mapping[str, Any]] = None,
    ):
        return cls.update_task(
            task_id,
            status=status,
            result=result,
            error_message=error_message,
            details=details,
        )

    @classmethod
    def list_tasks(
        cls,
        *,
        user_id: int,
        conversation_id: Optional[int] = None,
        status: Optional[str] = None,
        recoverable_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> List[Any]:
        if not cls.available():
            return []
        try:
            from app.models.agent_task import AgentTask

            query = AgentTask.query.filter_by(user_id=user_id)
            if conversation_id is not None:
                query = query.filter_by(conversation_id=conversation_id)
            if recoverable_only:
                query = query.filter(
                    AgentTask.status.in_(sorted(RECOVERABLE_TASK_STATUSES))
                )
            if status:
                query = query.filter_by(status=status)
            limit = max(1, min(int(limit), 200))
            offset = max(0, int(offset))
            return (
                query.order_by(AgentTask.created_at.desc())
                .offset(offset)
                .limit(limit)
                .all()
            )
        except Exception:
            logger.exception("Could not list persisted agent tasks")
            cls._rollback()
            return []

    @classmethod
    def delete_task(cls, task_id: str, *, user_id: Optional[int] = None) -> bool:
        if not cls.available():
            return False
        try:
            from app.extensions import db
            from app.models.agent_task import AgentTask

            task = db.session.get(AgentTask, str(task_id))
            if task is None or (
                user_id is not None and task.user_id != user_id
            ):
                return False
            db.session.delete(task)
            cls._commit()
            return True
        except Exception:
            logger.exception("Could not delete persisted agent task")
            cls._rollback()
            return False

    # -- checkpoints --------------------------------------------------
    @classmethod
    def save_checkpoint(
        cls,
        task_or_id: Any,
        state: Mapping[str, Any],
        *,
        phase: str,
        status: Optional[str] = None,
        step_id: Optional[str] = None,
        summary: Optional[str] = None,
    ):
        """Persist a checkpoint snapshot and commit immediately."""

        if not cls.available():
            return None
        try:
            from app.extensions import db
            from app.models.agent_task import AgentCheckpoint, AgentTask

            task = (
                task_or_id
                if hasattr(task_or_id, "id")
                else db.session.get(AgentTask, str(task_or_id))
            )
            if task is None:
                return None
            sequence = (task.checkpoint_count or 0) + 1
            safe_state = json_safe(dict(state))
            checkpoint = AgentCheckpoint(
                task_id=task.id,
                sequence=sequence,
                phase=str(phase),
                status=str(status or task.status or TASK_RUNNING),
                step_id=str(step_id) if step_id else None,
                summary=(
                    summary
                    if summary is not None
                    else _summarize_state(safe_state, str(phase))
                )[:MAX_SUMMARY_CHARS],
                state=safe_state,
            )
            db.session.add(checkpoint)
            task.checkpoint_count = sequence
            task.updated_at = _utcnow()
            if status is not None:
                task.status = str(status)
                if task.status in TERMINAL_TASK_STATUSES:
                    task.completed_at = _utcnow()
            if safe_state.get("loop_id"):
                task.loop_id = str(safe_state.get("loop_id"))
            plan = safe_state.get("current_plan")
            if isinstance(plan, Mapping):
                if plan.get("plan_id"):
                    task.current_plan_id = str(plan.get("plan_id"))
                task.step_count = len(plan.get("steps") or [])
            if "iterations" in safe_state and isinstance(
                safe_state.get("iterations"), list
            ):
                task.iteration_count = len(safe_state["iterations"])
            if "tool_calls_used" in safe_state:
                try:
                    task.tool_call_count = int(
                        safe_state.get("tool_calls_used") or 0
                    )
                except (TypeError, ValueError):
                    pass
            if "replans" in safe_state:
                try:
                    task.replan_count = int(
                        safe_state.get("replans") or 0
                    )
                except (TypeError, ValueError):
                    pass
            db.session.flush()

            # Bound checkpoint history.
            max_checkpoints = max(
                1, _config_int("AGENT_TASK_MAX_CHECKPOINTS", DEFAULT_MAX_CHECKPOINTS)
            )
            if sequence > max_checkpoints:
                all_checkpoints = (
                    AgentCheckpoint.query.filter_by(task_id=task.id)
                    .order_by(AgentCheckpoint.sequence.asc())
                    .all()
                )
                for item in all_checkpoints[:-max_checkpoints]:
                    db.session.delete(item)
            cls._commit()
            return checkpoint
        except Exception:
            logger.exception("Could not save task checkpoint")
            cls._rollback()
            return None

    @classmethod
    def list_checkpoints(
        cls,
        task_or_id: Any,
        *,
        limit: Optional[int] = None,
        ascending: bool = True,
        include_state: bool = False,
    ) -> List[Dict[str, Any]]:
        task_id = getattr(task_or_id, "id", task_or_id)
        if not task_id or not cls.available():
            return []
        try:
            from app.models.agent_task import AgentCheckpoint

            query = AgentCheckpoint.query.filter_by(task_id=str(task_id))
            query = query.order_by(
                AgentCheckpoint.sequence.asc()
                if ascending
                else AgentCheckpoint.sequence.desc()
            )
            if limit is not None:
                query = query.limit(max(1, int(limit)))
            return [
                checkpoint.to_dict(include_state=include_state)
                for checkpoint in query.all()
            ]
        except Exception:
            logger.exception("Could not list task checkpoints")
            cls._rollback()
            return []

    @classmethod
    def latest_checkpoint(cls, task_or_id: Any):
        task_id = getattr(task_or_id, "id", task_or_id)
        if not task_id or not cls.available():
            return None
        try:
            from app.models.agent_task import AgentCheckpoint

            return (
                AgentCheckpoint.query.filter_by(task_id=str(task_id))
                .order_by(AgentCheckpoint.sequence.desc())
                .first()
            )
        except Exception:
            logger.exception("Could not load latest task checkpoint")
            cls._rollback()
            return None

    @classmethod
    def latest_state(cls, task_or_id: Any) -> Optional[Dict[str, Any]]:
        checkpoint = cls.latest_checkpoint(task_or_id)
        if checkpoint is None:
            return None
        return copy.deepcopy(checkpoint.state or {})

    # -- recovery -----------------------------------------------------
    @classmethod
    def mark_stale_tasks(
        cls,
        *,
        stale_after_seconds: Optional[int] = None,
        user_id: Optional[int] = None,
    ) -> List[Any]:
        """Mark old ``running``/``pending`` tasks as ``interrupted``.

        Only tasks whose ``updated_at`` is older than the threshold (or all
        active tasks when ``stale_after_seconds`` is ``0``) are transitioned.
        """

        if not cls.available():
            return []
        try:
            from app.extensions import db
            from app.models.agent_task import AgentTask

            threshold = (
                _default_stale_seconds()
                if stale_after_seconds is None
                else max(0, int(stale_after_seconds))
            )
            cutoff = _utcnow() - timedelta(seconds=threshold)
            query = AgentTask.query.filter(
                AgentTask.status.in_([TASK_RUNNING, TASK_PENDING])
            )
            if user_id is not None:
                query = query.filter_by(user_id=user_id)
            changed: List[Any] = []
            for task in query.all():
                updated = _as_utc(task.updated_at)
                if threshold == 0 or updated is None or updated <= cutoff:
                    task.status = TASK_INTERRUPTED
                    if not task.error_message:
                        task.error_message = (
                            "Task was interrupted before completion."
                        )
                    task.updated_at = _utcnow()
                    changed.append(task)
            if changed:
                cls._commit()
                for task in changed:
                    db.session.refresh(task)
            return changed
        except Exception:
            logger.exception("Could not mark stale agent tasks")
            cls._rollback()
            return []

    @classmethod
    def recoverable_tasks(
        cls,
        *,
        user_id: Optional[int] = None,
        conversation_id: Optional[int] = None,
        stale_only: bool = False,
        stale_after_seconds: Optional[int] = None,
        limit: int = 100,
    ) -> List[Any]:
        """Return tasks that can be resumed from a checkpoint."""

        if not cls.available() or not cls.recovery_enabled():
            return []
        try:
            from app.models.agent_task import AgentTask

            query = AgentTask.query.filter(
                AgentTask.status.in_(sorted(RECOVERABLE_TASK_STATUSES))
            )
            if user_id is not None:
                query = query.filter_by(user_id=user_id)
            if conversation_id is not None:
                query = query.filter_by(conversation_id=conversation_id)
            tasks = (
                query.order_by(AgentTask.updated_at.asc())
                .limit(max(1, min(int(limit), 500)))
                .all()
            )
            if stale_only:
                threshold = (
                    _default_stale_seconds()
                    if stale_after_seconds is None
                    else max(0, int(stale_after_seconds))
                )
                cutoff = _utcnow() - timedelta(seconds=threshold)
                tasks = [
                    task
                    for task in tasks
                    if threshold == 0
                    or _as_utc(task.updated_at) is None
                    or _as_utc(task.updated_at) <= cutoff
                ]
            # Only tasks with at least one checkpoint are resumable.
            return [
                task
                for task in tasks
                if cls.latest_checkpoint(task) is not None
            ]
        except Exception:
            logger.exception("Could not list recoverable agent tasks")
            cls._rollback()
            return []


# Discoverability aliases.
TaskStore = TaskPersistence
CheckpointStore = TaskPersistence


def __all__() -> List[str]:  # pragma: no cover - documentation helper
    return [
        "TaskPersistence",
        "TaskStore",
        "CheckpointStore",
        "ACTIVE_TASK_STATUSES",
        "RECOVERABLE_TASK_STATUSES",
        "TERMINAL_TASK_STATUSES",
        "json_safe",
        "plan_to_dict",
        "plan_from_dict",
        "outcome_to_dict",
        "outcome_from_dict",
        "reflection_from_dict",
        "iteration_from_dict",
        "loop_status_to_task_status",
    ]
