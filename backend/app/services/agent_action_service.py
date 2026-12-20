"""Idempotent external actions with uncertain-state reconciliation.

An action is claimed with a persistent key
``f"{run_id}:{task_id}:{action_name}"`` before it executes:

* ``succeeded`` actions are replayed from their stored result,
* ``executing`` actions found by a later attempt mean the process died
  mid-action -> they become ``unknown`` and are never retried blindly,
* ``unknown`` actions must be reconciled by the owner before a retry,
* ``failed`` actions may be re-claimed and retried.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)

TASK_KEY_PART = "run"


class AgentActionError(RuntimeError):
    """The action record is invalid or already settled."""


class AgentActionUncertain(AgentActionError):
    """A previous attempt may have succeeded; reconcile before retrying."""


class AgentActionService:
    @staticmethod
    def available() -> bool:
        try:
            from flask import has_app_context

            if not has_app_context():
                return False

            from sqlalchemy import inspect

            from app.models import AgentActionRecord
            from extensions import db

            return inspect(db.engine).has_table(
                AgentActionRecord.__tablename__
            )
        except Exception:
            return False

    @staticmethod
    def build_key(run_id: int, task_id: Optional[int], action_name: str) -> str:
        return (
            f"{run_id}:{task_id if task_id is not None else TASK_KEY_PART}"
            f":{action_name}"
        )

    @classmethod
    def begin(
        cls,
        *,
        run_id: int,
        task_id: Optional[int],
        user_id: int,
        action_name: str,
    ) -> Dict[str, Any]:
        """Claim an action. Raises :class:`AgentActionUncertain` if needed."""
        from app.models import (
            ACTION_EXECUTING,
            ACTION_FAILED,
            ACTION_SUCCEEDED,
            ACTION_UNKNOWN,
            AgentActionRecord,
        )
        from extensions import db

        key = cls.build_key(run_id, task_id, action_name)
        record = AgentActionRecord.query.filter_by(
            idempotency_key=key
        ).first()

        if record is not None:
            if record.user_id != user_id:
                raise AgentActionError("Action belongs to another user.")

            if record.status == ACTION_SUCCEEDED:
                return {
                    "action_id": record.id,
                    "status": record.status,
                    "result": dict(record.result or {}),
                    "replayed": True,
                }

            if record.status == ACTION_EXECUTING:
                # Atomic transition: exactly one caller may mark it unknown.
                marked = (
                    AgentActionRecord.query
                    .filter_by(id=record.id, status=ACTION_EXECUTING)
                    .update(
                        {
                            "status": ACTION_UNKNOWN,
                            "error": (
                                "The previous attempt did not record a "
                                "result; it may have succeeded."
                            ),
                        },
                        synchronize_session=False,
                    )
                )
                db.session.commit()
                raise AgentActionUncertain(
                    "A previous attempt is in an unknown state. "
                    "Reconcile the action before retrying."
                    if marked
                    else "The action must be reconciled before it is retried."
                )

            if record.status == ACTION_UNKNOWN:
                raise AgentActionUncertain(
                    "The action must be reconciled before it is retried."
                )

            if record.status != ACTION_FAILED:
                raise AgentActionError(
                    f"The action is already {record.status}."
                )

            claimed = (
                AgentActionRecord.query
                .filter_by(id=record.id, status=ACTION_FAILED)
                .update(
                    {"status": ACTION_EXECUTING, "error": None},
                    synchronize_session=False,
                )
            )
            db.session.commit()
            if not claimed:
                raise AgentActionError(
                    "The action was claimed concurrently."
                )
            return {
                "action_id": record.id,
                "status": ACTION_EXECUTING,
                "result": {},
                "replayed": False,
            }

        record = AgentActionRecord(
            run_id=run_id,
            task_id=task_id,
            user_id=user_id,
            action_name=action_name[:80],
            idempotency_key=key,
            status=ACTION_EXECUTING,
        )
        db.session.add(record)
        try:
            db.session.commit()
        except Exception:
            db.session.rollback()
            raise AgentActionError(
                "The action is already in progress."
            )

        return {
            "action_id": record.id,
            "status": record.status,
            "result": {},
            "replayed": False,
        }

    @classmethod
    def complete(
        cls,
        action_id: int,
        *,
        result: Optional[Dict[str, Any]] = None,
        error: Optional[str] = None,
    ) -> bool:
        from app.models import (
            ACTION_FAILED,
            ACTION_SUCCEEDED,
            AgentActionRecord,
        )
        from extensions import db

        record = db.session.get(AgentActionRecord, action_id)
        if record is None:
            return False

        record.status = ACTION_FAILED if error else ACTION_SUCCEEDED
        record.result = result or {}
        record.error = (error or "")[:2000] or None
        db.session.commit()
        return True

    @classmethod
    def reconcile(
        cls,
        action_id: int,
        *,
        user_id: int,
        status: str,
        result: Optional[Dict[str, Any]] = None,
        note: Optional[str] = None,
        confirm: bool = False,
    ) -> Dict[str, Any]:
        """Resolve an ``unknown`` action as succeeded or failed (owner only).

        Requires explicit confirmation, is atomic (concurrent reconciliations
        cannot both win), and appends an audit entry.
        """
        from datetime import datetime, timezone

        from app.models import (
            ACTION_FAILED,
            ACTION_SUCCEEDED,
            ACTION_UNKNOWN,
            AgentActionRecord,
        )
        from extensions import db

        normalized = str(status or "").strip().lower()
        if normalized not in (ACTION_SUCCEEDED, ACTION_FAILED):
            raise ValueError(
                "status must be 'succeeded' or 'failed'."
            )

        record = db.session.get(AgentActionRecord, action_id)
        if record is None:
            raise LookupError("Action not found.")
        if record.user_id != user_id:
            raise PermissionError("Action belongs to another user.")

        if confirm is not True:
            raise ValueError(
                "Explicit confirmation is required to reconcile an action."
            )

        if record.status != ACTION_UNKNOWN:
            raise AgentActionError(
                f"Only unknown actions can be reconciled "
                f"(status: {record.status})."
            )

        entry = {
            "by": user_id,
            "at": datetime.now(timezone.utc).isoformat(),
            "decision": normalized,
            "note": str(note or "")[:1000],
        }
        log = list(record.reconciliation_log or []) + [entry]
        merged_result = result or dict(record.result or {})

        # Atomic compare-and-set: a concurrent reconciliation loses.
        updated = (
            AgentActionRecord.query
            .filter_by(id=action_id, status=ACTION_UNKNOWN)
            .update(
                {
                    "status": normalized,
                    "result": merged_result,
                    "reconciled_by": user_id,
                    "reconciliation_log": log,
                    "error": (str(note)[:2000] if note else record.error),
                },
                synchronize_session=False,
            )
        )
        db.session.commit()

        if not updated:
            raise AgentActionError(
                "The action was already reconciled."
            )

        db.session.refresh(record)
        return record.to_dict()
