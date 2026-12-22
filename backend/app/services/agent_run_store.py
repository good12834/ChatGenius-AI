"""Persistence for multi-agent runs, tasks, results and executions.

All writes are best-effort: a persistence failure never breaks a running
agent turn. Every read/write is scoped by ``user_id`` for ownership.
"""

from __future__ import annotations

import logging
import threading
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)

DEFAULT_RETENTION_DAYS = 30
MAX_STORED_ANSWER_CHARS = 20000


class AgentRunControl:
    """In-process cancellation registry for running multi-agent runs."""

    _lock = threading.Lock()
    _events: Dict[int, threading.Event] = {}

    @classmethod
    def register(cls, run_id: int) -> threading.Event:
        event = threading.Event()
        with cls._lock:
            cls._events[run_id] = event
        return event

    @classmethod
    def cancel(cls, run_id: int) -> bool:
        with cls._lock:
            event = cls._events.get(run_id)
        if event is None:
            return False
        event.set()
        return True

    @classmethod
    def is_active(cls, run_id: int) -> bool:
        with cls._lock:
            return run_id in cls._events

    @classmethod
    def release(cls, run_id: int) -> None:
        with cls._lock:
            cls._events.pop(run_id, None)

    @classmethod
    def reset(cls) -> None:
        with cls._lock:
            cls._events.clear()


class AgentRunStore:
    """DB-backed history for multi-agent runs."""

    @staticmethod
    def available() -> bool:
        try:
            from flask import has_app_context

            if not has_app_context():
                return False

            from sqlalchemy import inspect

            from app.models import AgentRun
            from extensions import db

            return inspect(db.engine).has_table(AgentRun.__tablename__)
        except Exception:
            return False

    @staticmethod
    def _rollback() -> None:
        try:
            from extensions import db

            db.session.rollback()
        except Exception:  # pragma: no cover - defensive
            pass

    @classmethod
    def create_run(
        cls,
        *,
        user_id: int,
        conversation_id: Optional[int],
        task_id: str,
        message: str,
        requested_model: str,
        plan: Optional[Dict[str, Any]] = None,
    ):
        try:
            from app.models import AgentRun
            from extensions import db

            run = AgentRun(
                user_id=user_id,
                conversation_id=conversation_id,
                task_id=str(task_id)[:64],
                message=(message or "")[:20000],
                requested_model=(requested_model or "")[:64],
                status="running",
                plan=plan or {},
            )
            db.session.add(run)
            db.session.commit()
            return run
        except Exception:
            logger.warning("Could not create agent run", exc_info=True)
            cls._rollback()
            return None

    @classmethod
    def record_turn(cls, run, result, *, cancelled: bool = False) -> Optional[Any]:
        """Persist tasks, results and executions from a supervisor result."""
        if run is None or result is None:
            return run

        try:
            from app.models import (
                AgentExecutionRecord,
                AgentMessageRecord,
                AgentResultRecord,
                AgentRun,
                AgentRunTask,
            )
            from extensions import db

            now = datetime.now(timezone.utc)
            result_data = result.data or {}
            steps = result_data.get("steps") or []
            artifacts = [
                item
                for item in (result_data.get("artifacts") or [])
                if isinstance(item, dict)
            ]
            artifact_ids_by_step: Dict[str, list] = {}
            for artifact in artifacts:
                source_step = artifact.get("source_step_id")
                if source_step:
                    artifact_ids_by_step.setdefault(
                        str(source_step), []
                    ).append(artifact.get("artifact_id"))
            children: Dict[str, Any] = {}
            for child in result.children or []:
                if child is not None:
                    children.setdefault(child.agent, child)

            completed = failed = skipped = 0

            step_status = {
                str(step.get("step_id")): str(step.get("status") or "pending")
                for step in steps
            }
            step_agents = {
                str(step.get("step_id")): str(step.get("agent") or "")
                for step in steps
            }

            plan = run.plan or {}
            knowledge_base_id = (
                plan.get("knowledge_base_id")
                if isinstance(plan.get("knowledge_base_id"), int)
                else None
            )
            uploaded_file_ids = []
            if isinstance(plan.get("file_ids"), list):
                uploaded_file_ids += [
                    item for item in plan["file_ids"] if isinstance(item, int)
                ]
            if isinstance(plan.get("file_id"), int):
                uploaded_file_ids.append(plan["file_id"])

            for index, step in enumerate(steps):
                status = str(step.get("status") or "pending")
                step_id = str(step.get("step_id") or f"step_{index + 1}")
                task_row = AgentRunTask(
                    run_id=run.id,
                    user_id=run.user_id,
                    step_id=step_id,
                    agent_name=str(step.get("agent") or "agent")[:60],
                    task=step.get("task"),
                    status=status,
                    attempts=int(step.get("attempts") or 0),
                    duration_ms=step.get("duration_ms"),
                    error=step.get("error"),
                    depends_on=list(step.get("depends_on") or []),
                    completed_at=(
                        now
                        if status in ("completed", "failed", "skipped")
                        else None
                    ),
                )
                db.session.add(task_row)
                db.session.flush()

                child = children.get(task_row.agent_name)

                task_row.execution_context = {
                    "task_description": task_row.task,
                    "assigned_agent": task_row.agent_name,
                    "agent_config_snapshot": {
                        "tools_used": (
                            list(child.tools_used) if child else []
                        ),
                        "provider": (
                            (child.data or {}).get("provider")
                            if child
                            else None
                        ),
                        "model": (
                            (child.data or {}).get("model")
                            if child
                            else None
                        ),
                    },
                    "input_payload": {
                        "message": (run.message or "")[:4000],
                        "conversation_id": run.conversation_id,
                        "requested_model": run.requested_model,
                        "step_id": step_id,
                    },
                    "knowledge_base_id": knowledge_base_id,
                    "uploaded_file_ids": uploaded_file_ids,
                    # Recorded for audit only; never restored as a grant.
                    "tool_permissions": (
                        list(child.tools_used) if child else []
                    ),
                    "dependency_results": [
                        {
                            "step_id": dependency,
                            "agent": step_agents.get(dependency),
                            "status": step_status.get(dependency),
                            "artifact_ids": artifact_ids_by_step.get(
                                str(dependency), []
                            ),
                        }
                        for dependency in (step.get("depends_on") or [])
                    ],
                    "execution_status": status,
                    "retry_count": max(0, int(task_row.attempts or 0) - 1),
                    "requires_approval": bool(
                        step.get("requires_approval")
                    ),
                    "delegated_by": step.get("delegated_by"),
                    "delegation_reason": step.get("delegation_reason"),
                    "artifact_inputs": list(
                        step.get("artifact_inputs") or []
                    ),
                    "artifact_outputs": list(
                        step.get("artifact_outputs")
                        or artifact_ids_by_step.get(step_id, [])
                    ),
                }

                if child is not None:
                    db.session.add(AgentResultRecord(
                        run_id=run.id,
                        task_id=task_row.id,
                        user_id=run.user_id,
                        agent_name=task_row.agent_name,
                        success=bool(child.success),
                        answer=(child.answer or "")[:MAX_STORED_ANSWER_CHARS],
                        data=dict(child.data or {}),
                        error=child.error,
                        tools_used=list(child.tools_used or []),
                        duration_ms=child.duration_ms,
                    ))

                attempts = max(1, task_row.attempts)
                for attempt in range(1, attempts + 1):
                    final = attempt == attempts
                    db.session.add(AgentExecutionRecord(
                        run_id=run.id,
                        task_id=task_row.id,
                        user_id=run.user_id,
                        agent_name=task_row.agent_name,
                        step_id=task_row.step_id,
                        attempt=attempt,
                        status=status if final else "failed",
                        error=(
                            task_row.error
                            if final
                            else "Retried after a failed attempt."
                        ),
                        duration_ms=(
                            task_row.duration_ms if final else None
                        ),
                        finished_at=now,
                    ))

                completed += status == "completed"
                failed += status == "failed"
                skipped += status == "skipped"

            verification = (result.data or {}).get("verification") or {}
            aggregation = (result.data or {}).get("aggregation") or {}
            workflow_plan = result_data.get("workflow_plan")
            classification = result_data.get("classification")
            if isinstance(workflow_plan, dict) and not (
                run.plan or {}
            ).get("unified_plan"):
                run.plan = {
                    **dict(run.plan or {}),
                    "unified_plan": workflow_plan,
                    "classification": classification,
                }

            cancelled = cancelled or any(
                str(step.get("status")) == "skipped"
                and "cancel" in str(step.get("error") or "").lower()
                for step in steps
            )

            # A cancel may have been requested from another request while
            # this turn was running; read the stored status so it is not
            # overwritten by the final result.
            stored_status = (
                db.session.query(AgentRun.status)
                .filter(AgentRun.id == run.id)
                .scalar()
            )

            if cancelled or stored_status == "cancelled":
                run.status = "cancelled"
            elif not result.success:
                run.status = "failed"
            elif verification.get("completeness") == "complete":
                run.status = "completed"
            else:
                run.status = "partial"

            run.agent_count = len(steps)
            run.completed_count = completed
            run.failed_count = failed
            run.skipped_count = skipped
            run.duration_ms = result.duration_ms
            run.error_message = result.error
            run.completed_at = now
            run.result = {
                "answer": (result.answer or "")[:MAX_STORED_ANSWER_CHARS],
                "completeness": verification.get("completeness"),
                "agents": (result.data or {}).get("agent_plan") or [],
                "conflicts": len(aggregation.get("conflicts") or []),
                "citation_issues": len(
                    aggregation.get("citation_issues") or []
                ),
                "schema_issues": len(
                    aggregation.get("schema_issues") or []
                ),
                "duplicates_removed": aggregation.get(
                    "duplicates_removed", 0
                ),
                "sources": (
                    (result.data or {}).get("sources") or []
                )[:50],
                "workflow_state": result_data.get("workflow_state") or {},
                "artifacts": artifacts[:50],
                "artifact_handoffs": (
                    result_data.get("artifact_handoffs") or []
                )[:100],
                "coordination": result_data.get("coordination") or {},
                "shared_state": result_data.get("shared_state") or {},
                "approval_requirements": (
                    result_data.get("approval_requirements") or []
                )[:20],
                "verification": verification,
            }

            # Messages persisted by the bus during the turn belong to this run.
            AgentMessageRecord.query.filter_by(
                task_id=run.task_id, user_id=run.user_id, run_id=None
            ).update({"run_id": run.id}, synchronize_session=False)

            db.session.commit()
            return run
        except Exception:
            logger.warning("Could not record agent run", exc_info=True)
            cls._rollback()
            return run

    @classmethod
    def mark_cancelled(cls, run_id: int, user_id: int) -> bool:
        try:
            from app.models import AgentRun
            from extensions import db

            run = AgentRun.query.filter_by(
                id=run_id, user_id=user_id
            ).first()
            if run is None:
                return False
            if run.status in ("pending", "running"):
                # Record the request; the worker finalizes the status after
                # it finishes the active step (never before).
                run.cancel_requested_at = datetime.now(timezone.utc)
                db.session.commit()
            return True
        except Exception:
            logger.warning("Could not cancel agent run", exc_info=True)
            cls._rollback()
            return False

    @classmethod
    def mark_stale(
        cls,
        stale_after_seconds: Optional[int] = None,
        *,
        user_id: Optional[int] = None,
    ) -> int:
        """Mark abandoned running runs as interrupted so they can resume."""
        try:
            from flask import current_app, has_app_context

            if stale_after_seconds is None:
                stale_after_seconds = 600
                if has_app_context():
                    stale_after_seconds = int(
                        current_app.config.get(
                            "AGENT_RUN_STALE_SECONDS", 600
                        )
                    )

            from app.models import AgentRun
            from extensions import db

            cutoff = datetime.now(timezone.utc) - timedelta(
                seconds=max(60, int(stale_after_seconds))
            )
            query = AgentRun.query.filter(
                AgentRun.status.in_(("pending", "running")),
                AgentRun.started_at < cutoff,
            )
            if isinstance(user_id, int):
                query = query.filter(AgentRun.user_id == user_id)
            count = query.update(
                {"status": "interrupted"}, synchronize_session=False
            )
            db.session.commit()
            return int(count or 0)
        except Exception:
            logger.warning("Could not mark stale runs", exc_info=True)
            cls._rollback()
            return 0

    @classmethod
    def prune(cls, retention_days: Optional[int] = None) -> int:
        """Delete runs older than the retention window (cascades children)."""
        try:
            from flask import current_app, has_app_context

            if retention_days is None:
                retention_days = DEFAULT_RETENTION_DAYS
                if has_app_context():
                    retention_days = int(
                        current_app.config.get(
                            "AGENT_RUN_RETENTION_DAYS",
                            DEFAULT_RETENTION_DAYS,
                        )
                    )

            from app.models import AgentRun
            from extensions import db

            cutoff = datetime.now(timezone.utc) - timedelta(
                days=max(1, int(retention_days))
            )
            runs = AgentRun.query.filter(
                AgentRun.created_at < cutoff
            ).all()
            count = len(runs)
            for run in runs:
                db.session.delete(run)
            db.session.commit()
            return count
        except Exception:
            logger.warning("Could not prune agent runs", exc_info=True)
            cls._rollback()
            return 0
