"""Repair session lifecycle: start, cancel, recover and resume.

Exposes the existing :class:`IterativeRepairService` as a recoverable session.
Cancellation is cooperative (checked between iterations); a server restart
leaves the session stale and it is marked ``interrupted`` so it can be
resumed. Resume is guarded by an atomic status claim and an idempotency key,
revalidates plan ownership, and never re-runs a step that already produced a
pending proposal.
"""

from __future__ import annotations

import logging
import threading
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)

DEFAULT_STALE_SECONDS = 600
MAX_SESSION_ITERATIONS = 5


def _now() -> datetime:
    return datetime.now(timezone.utc)


class RepairSessionControl:
    """In-process cancellation events for active repair sessions."""

    _lock = threading.Lock()
    _events: Dict[int, threading.Event] = {}

    @classmethod
    def register(cls, session_id: int) -> threading.Event:
        event = threading.Event()
        with cls._lock:
            cls._events[session_id] = event
        return event

    @classmethod
    def cancel(cls, session_id: int) -> bool:
        with cls._lock:
            event = cls._events.get(session_id)
        if event is None:
            return False
        event.set()
        return True

    @classmethod
    def release(cls, session_id: int) -> None:
        with cls._lock:
            cls._events.pop(session_id, None)

    @classmethod
    def reset(cls) -> None:
        with cls._lock:
            cls._events.clear()


class RepairSessionService:
    # ------------------------------------------------------------------
    @classmethod
    def mark_interrupted(
        cls, stale_after_seconds: Optional[int] = None
    ) -> int:
        """A running session with no update for a while is recoverable."""
        try:
            from flask import current_app, has_app_context

            if stale_after_seconds is None:
                stale_after_seconds = DEFAULT_STALE_SECONDS
                if has_app_context():
                    stale_after_seconds = int(current_app.config.get(
                        "REPAIR_SESSION_STALE_SECONDS",
                        DEFAULT_STALE_SECONDS,
                    ))

            from app.models import (
                ACTIVE_SESSION_STATUSES,
                SESSION_INTERRUPTED,
                RepairSessionRecord,
            )
            from extensions import db

            cutoff = _now() - timedelta(
                seconds=max(60, int(stale_after_seconds))
            )
            count = (
                RepairSessionRecord.query
                .filter(
                    RepairSessionRecord.status.in_(
                        ACTIVE_SESSION_STATUSES
                    ),
                    RepairSessionRecord.updated_at < cutoff,
                )
                .update(
                    {
                        "status": SESSION_INTERRUPTED,
                        "recovery_status": "interrupted",
                    },
                    synchronize_session=False,
                )
            )
            db.session.commit()
            return int(count or 0)
        except Exception:
            logger.warning("Could not mark stale repair sessions", exc_info=True)
            return 0

    @classmethod
    def create(
        cls,
        user_id: int,
        *,
        error_text: str,
        plan_id: Optional[int] = None,
        approved_scope: Optional[list] = None,
        test_files: Optional[list] = None,
        max_iterations: int = 3,
    ):
        from app.models import SESSION_QUEUED, RepairSessionRecord
        from extensions import db

        record = RepairSessionRecord(
            user_id=user_id,
            plan_id=plan_id,
            status=SESSION_QUEUED,
            error_text=(error_text or "")[:20000],
            approved_scope=list(approved_scope or []),
            test_files=list(test_files or []),
            max_iterations=max(
                1, min(MAX_SESSION_ITERATIONS, int(max_iterations))
            ),
            started_at=_now(),
        )
        db.session.add(record)
        db.session.commit()
        return record

    @classmethod
    def get(cls, session_id: int, user_id: int):
        from app.models import RepairSessionRecord

        return RepairSessionRecord.query.filter_by(
            id=session_id, user_id=user_id
        ).first()

    @classmethod
    def list(cls, user_id: int, limit: int = 20):
        from app.models import RepairSessionRecord

        return (
            RepairSessionRecord.query.filter_by(user_id=user_id)
            .order_by(RepairSessionRecord.id.desc())
            .limit(max(1, min(50, int(limit))))
            .all()
        )

    # ------------------------------------------------------------------
    # request_cancel / resume / run_worker are attached below as
    # class-callable static methods.


# Implementation functions (kept module-level for readability).
def _get(session_id, user_id):
    from app.models import RepairSessionRecord

    return RepairSessionRecord.query.filter_by(
        id=session_id, user_id=user_id
    ).first()


def _request_cancel(session_id: int, user_id: int) -> Dict[str, Any]:
    from app.models import ACTIVE_SESSION_STATUSES
    from extensions import db

    record = _get(session_id, user_id)
    if record is None:
        raise LookupError("Repair session not found.")

    if record.status not in ACTIVE_SESSION_STATUSES:
        return {
            "signalled": False,
            "already_finished": True,
            "status": record.status,
        }

    record.cancel_requested_at = _now()
    record.status = "cancel_requested"
    db.session.commit()

    signalled = RepairSessionControl.cancel(session_id)
    return {"signalled": signalled, "status": record.status}


def _resume(
    session_id: int,
    user_id: int,
    *,
    idempotency_key: Optional[str] = None,
) -> Dict[str, Any]:
    from app.models import (
        RESUMABLE_SESSION_STATUSES,
        RepairIterationRecord,
        RepairSessionRecord,
    )
    from extensions import db

    RepairSessionService.mark_interrupted()

    record = _get(session_id, user_id)
    if record is None:
        raise LookupError("Repair session not found.")

    key = (idempotency_key or f"resume:{record.id}").strip()[:100]

    if (record.result or {}).get("last_resume_key") == key:
        return {
            "resumed": False,
            "idempotent_replay": True,
            "session": record.to_dict(),
        }

    claimed = (
        RepairSessionRecord.query
        .filter(
            RepairSessionRecord.id == record.id,
            RepairSessionRecord.user_id == user_id,
            RepairSessionRecord.status.in_(RESUMABLE_SESSION_STATUSES),
        )
        .update(
            {
                "status": "running",
                "recovery_status": "resumed",
                "recovered_at": _now(),
            },
            synchronize_session=False,
        )
    )
    db.session.commit()

    if not claimed:
        raise ValueError("The repair session is not resumable.")

    db.session.refresh(record)

    # Revalidate ownership of the original plan.
    if record.plan_id is not None:
        from app.models import DebuggingPlanRecord

        plan_record = DebuggingPlanRecord.query.filter_by(
            id=record.plan_id, user_id=user_id
        ).first()
        if plan_record is None:
            record.status = "failed"
            record.error_message = (
                "The original debugging plan is no longer available."
            )
            db.session.commit()
            raise PermissionError(
                "The original debugging plan is not available to this user."
            )

    # Never silently restart an external action: attach an existing
    # pending proposal instead of generating another one.
    if record.proposal_id:
        from app.services.patch_proposal_service import PatchProposalService

        existing = PatchProposalService.get(record.proposal_id, user_id)
        if existing is not None and existing.status == "pending":
            record.status = "completed"
            record.recovery_status = "proposal_preserved"
            record.completed_at = _now()
            db.session.commit()
            return {
                "resumed": False,
                "attached_proposal": record.proposal_id,
                "session": record.to_dict(),
            }

    last_iteration = (
        RepairIterationRecord.query
        .filter_by(session_id=record.id)
        .order_by(RepairIterationRecord.iteration.desc())
        .first()
    )
    start_iteration = int(record.current_iteration or 0) + 1
    initial_hint = (last_iteration.feedback if last_iteration else "") or ""

    payload = dict(record.result or {})
    payload["last_resume_key"] = key
    record.result = payload
    db.session.commit()

    return {
        "resumed": True,
        "session": record.to_dict(),
        "start_iteration": start_iteration,
        "initial_hint": initial_hint,
    }


def _run_worker(
    app,
    session_id: int,
    user_id: int,
    *,
    start_iteration: int = 1,
    initial_hint: str = "",
) -> None:
    with app.app_context():
        from app.models import RepairSessionRecord
        from extensions import db

        record = db.session.get(RepairSessionRecord, session_id)
        if record is None or record.status not in (
            "queued", "running"
        ):
            return

        record.status = "running"
        record.started_at = record.started_at or _now()
        db.session.commit()

        cancel = RepairSessionControl.register(session_id)

        try:
            plan_data = None
            if record.plan_id is not None:
                from app.models import DebuggingPlanRecord

                plan_record = DebuggingPlanRecord.query.filter_by(
                    id=record.plan_id, user_id=user_id
                ).first()
                plan_data = (plan_record.plan if plan_record else None)

            root = app.config.get("AGENT_REPOSITORY_ROOT")

            def generate(prompt: str) -> str:
                from app.agents.ai_router import UnifiedAIRouter

                answer = UnifiedAIRouter.generate(prompt, "auto")
                return str((answer or {}).get("answer") or "")

            def on_iteration(item) -> None:
                current = db.session.get(RepairSessionRecord, session_id)
                if current is not None:
                    current.current_iteration = item.iteration
                    db.session.commit()

            from app.services.iterative_repair_service import (
                IterativeRepairService,
            )

            result = IterativeRepairService(
                root, max_iterations=record.max_iterations
            ).run(
                error_text=record.error_text,
                generate_fn=generate,
                test_files=list(record.test_files or []),
                approved_scope=list(record.approved_scope or []),
                plan=plan_data,
                cancel_event=cancel,
                user_id=user_id,
                plan_id=record.plan_id,
                start_iteration=start_iteration,
                initial_hint=initial_hint,
                session_id=session_id,
                on_iteration=on_iteration,
            )

            current = db.session.get(RepairSessionRecord, session_id)
            if current is None:
                return

            mapping = {
                "repaired": "completed",
                "cancelled": "cancelled",
            }
            current.status = mapping.get(result.status, "failed")
            current.proposal_id = result.proposal_id
            current.result = {
                **result.to_dict(),
                "final_diff": (result.final_diff or "")[:20000],
            }
            current.error_message = (
                None if result.status == "repaired" else result.reason
            )
            current.completed_at = _now()
            db.session.commit()
        except Exception:
            logger.exception("Repair session worker failed")
            try:
                current = db.session.get(RepairSessionRecord, session_id)
                if current is not None:
                    current.status = "failed"
                    current.error_message = "The repair worker failed."
                    current.completed_at = _now()
                    db.session.commit()
            except Exception:
                db.session.rollback()
        finally:
            RepairSessionControl.release(session_id)
            db.session.remove()


# Public classmethods that delegate to the functions above.
RepairSessionService.request_cancel = staticmethod(_request_cancel)
RepairSessionService.resume = staticmethod(_resume)
RepairSessionService.run_worker = staticmethod(_run_worker)
