"""Approved debugging execution (11.5.5).

Turns an approved debugging plan into a reviewed patch proposal, enforces the
approved file scope, applies it through the existing patch engine (temporary
workspace validation, backups, rollback) and records the outcome.

Lifecycle: ``pending -> approved -> executing -> success | failed | cancelled``
and ``unknown`` when a previous attempt may have happened but was not recorded.

Safeguards:
* a generated plan is never an approval,
* unapproved patches never execute,
* an approval expires and is bound to the plan version,
* a patch outside the approved scope is rejected,
* a failed execution rolls back and keeps the diagnostic evidence,
* an ``unknown`` action is never retried automatically.
"""

from __future__ import annotations

import hashlib
import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

EXEC_PENDING = "pending"
EXEC_APPROVED = "approved"
EXEC_EXECUTING = "executing"
EXEC_SUCCESS = "success"
EXEC_FAILED = "failed"
EXEC_CANCELLED = "cancelled"
EXEC_UNKNOWN = "unknown"

EXECUTION_STATUSES = (
    EXEC_PENDING,
    EXEC_APPROVED,
    EXEC_EXECUTING,
    EXEC_SUCCESS,
    EXEC_FAILED,
    EXEC_CANCELLED,
    EXEC_UNKNOWN,
)

DEFAULT_APPROVAL_TTL_SECONDS = 3600
MAX_ERROR_CHARS = 1000


class DebuggingExecutionError(RuntimeError):
    """The repair could not be prepared or executed."""


class DebuggingExecutionDenied(DebuggingExecutionError):
    """Approval, scope or ownership check failed."""


class DebuggingExecutionService:
    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    @staticmethod
    def _record(plan_id: int, user_id: int):
        from app.models import DebuggingPlanRecord

        return DebuggingPlanRecord.query.filter_by(
            id=plan_id, user_id=user_id
        ).first()

    @staticmethod
    def _plan_hash(plan: Dict[str, Any]) -> str:
        strategies = [
            {
                "title": item.get("title"),
                "files": item.get("affected_files"),
                "steps": [step.get("action") for step in item.get("steps") or []],
            }
            for item in (plan or {}).get("strategies") or []
        ]
        payload = f"{plan.get('root_cause_id')}|{strategies}"
        return hashlib.sha1(payload.encode("utf-8")).hexdigest()

    @staticmethod
    def _state(record) -> Dict[str, Any]:
        return dict((record.plan or {}).get("execution") or {})

    @classmethod
    def _save_state(cls, record, state: Dict[str, Any]) -> None:
        from extensions import db

        plan = dict(record.plan or {})
        plan["execution"] = state
        record.plan = plan
        db.session.commit()

    @classmethod
    def _audit(
        cls,
        user_id: int,
        status: str,
        details: Dict[str, Any],
    ) -> None:
        try:
            from app.models.audit_log import AuditLog
            from extensions import db

            db.session.add(AuditLog(
                user_id=int(user_id),
                category="debugging",
                action="execute_repair",
                status=status,
                details=details,
            ))
            db.session.commit()
        except Exception:
            logger.debug("Debugging audit log skipped", exc_info=True)
            try:
                from extensions import db

                db.session.rollback()
            except Exception:
                pass

    @staticmethod
    def _now() -> str:
        return datetime.now(timezone.utc).isoformat()

    @staticmethod
    def _approval_ttl() -> int:
        try:
            from flask import current_app, has_app_context

            if has_app_context():
                return max(
                    1,
                    int(current_app.config.get(
                        "DEBUG_EXECUTION_APPROVAL_TTL_SECONDS",
                        DEFAULT_APPROVAL_TTL_SECONDS,
                    )),
                )
        except Exception:
            pass
        return DEFAULT_APPROVAL_TTL_SECONDS

    @staticmethod
    def _repository_root(explicit: Optional[str]) -> str:
        if explicit:
            return explicit
        try:
            from flask import current_app, has_app_context

            if has_app_context():
                return str(
                    current_app.config.get("AGENT_REPOSITORY_ROOT") or ""
                )
        except Exception:
            pass
        return ""

    @staticmethod
    def _action_name(plan_id: int, proposal_id: str) -> str:
        return f"debug_execute_{plan_id}_{proposal_id}"[:80]

    # ------------------------------------------------------------------
    # 1. Preparation
    # ------------------------------------------------------------------
    @classmethod
    def prepare(
        cls,
        plan_id: int,
        user_id: int,
        *,
        patches: List[Dict[str, Any]],
        approved_paths: Optional[List[str]] = None,
        conversation_id: Optional[int] = None,
        repository_root: Optional[str] = None,
        run_checks: bool = False,
    ) -> Dict[str, Any]:
        from app.services.patch_proposal_service import PatchProposalService

        record = cls._record(plan_id, user_id)
        if record is None:
            raise LookupError("Debugging plan not found.")

        state = cls._state(record)
        if state.get("status") in (
            EXEC_APPROVED, EXEC_EXECUTING, EXEC_SUCCESS, EXEC_UNKNOWN
        ):
            raise DebuggingExecutionError(
                f"The repair is already {state['status']}."
            )

        scope = [
            str(item).strip().replace("\\", "/")
            for item in (approved_paths or [])
            if str(item).strip()
        ]
        if not scope:
            top = ((record.plan or {}).get("strategies") or [{}])[0]
            scope = [
                str(item).replace("\\", "/")
                for item in (top.get("affected_files") or [])
            ]
        if not scope:
            raise DebuggingExecutionDenied(
                "No approved files were provided for this repair."
            )

        root = cls._repository_root(repository_root)
        if not root:
            raise DebuggingExecutionError(
                "No repository is configured for repairs."
            )

        if not isinstance(patches, list) or not patches:
            raise DebuggingExecutionError("A patch set is required.")

        for patch in patches:
            path = str((patch or {}).get("path") or "").replace("\\", "/")
            if not any(
                path == allowed
                or path.startswith(allowed.rstrip("/") + "/")
                for allowed in scope
            ):
                raise DebuggingExecutionDenied(
                    f"{path or '(missing path)'} is outside the approved "
                    "scope."
                )

        outcome = PatchProposalService.create(
            user_id=user_id,
            repository_root=root,
            patches=patches,
            conversation_id=conversation_id,
            run_checks=run_checks,
        )
        if not outcome.get("success"):
            raise DebuggingExecutionError(
                "The patch set is invalid: "
                + "; ".join(outcome.get("errors") or ["unknown error"])
            )

        proposal = outcome["proposal"]

        state = {
            "status": EXEC_PENDING,
            "proposal_id": proposal["proposal_id"],
            "approved_paths": scope,
            "plan_hash": cls._plan_hash(record.plan),
            "prepared_at": cls._now(),
            "approved_at": None,
            "approved_by": None,
            "completed_at": None,
            "error": None,
            "applied": [],
        }
        cls._save_state(record, state)
        cls._audit(user_id, "prepared", {
            "plan_id": record.id,
            "proposal_id": proposal["proposal_id"],
            "approved_paths": scope,
        })

        return {
            "status": state["status"],
            "plan_id": record.id,
            "proposal": proposal,
            "approved_paths": scope,
            "checks": proposal.get("checks"),
        }

    # ------------------------------------------------------------------
    # 2. Explicit approval
    # ------------------------------------------------------------------
    @classmethod
    def approve(
        cls,
        plan_id: int,
        user_id: int,
        *,
        proposal_id: str,
        confirm: bool = False,
    ) -> Dict[str, Any]:
        from app.services.patch_proposal_service import PatchProposalService

        record = cls._record(plan_id, user_id)
        if record is None:
            raise LookupError("Debugging plan not found.")

        state = cls._state(record)
        if state.get("proposal_id") != proposal_id:
            raise DebuggingExecutionDenied(
                "The proposal does not belong to this plan."
            )
        if state.get("status") != EXEC_PENDING:
            raise DebuggingExecutionError(
                f"The repair is already {state.get('status')}."
            )
        if confirm is not True:
            raise DebuggingExecutionDenied(
                "Explicit approval is required."
            )

        proposal = PatchProposalService.get(proposal_id, user_id)
        if proposal is None:
            raise LookupError("Patch proposal not found.")
        if proposal.status != "pending":
            raise DebuggingExecutionError(
                f"The proposal is already {proposal.status}."
            )

        state.update(
            status=EXEC_APPROVED,
            approved_at=cls._now(),
            approved_by=user_id,
        )
        cls._save_state(record, state)
        cls._audit(user_id, "approved", {
            "plan_id": record.id,
            "proposal_id": proposal_id,
            "approved_paths": state.get("approved_paths"),
        })

        return dict(state)

    # ------------------------------------------------------------------
    # 3. Execution
    # ------------------------------------------------------------------
    @classmethod
    def execute(
        cls,
        plan_id: int,
        user_id: int,
        *,
        cancel_event=None,
        idempotency_key: Optional[str] = None,
    ) -> Dict[str, Any]:
        from app.services.patch_proposal_service import PatchProposalService

        record = cls._record(plan_id, user_id)
        if record is None:
            raise LookupError("Debugging plan not found.")

        state = cls._state(record)

        if cancel_event is not None and cancel_event.is_set():
            state.update(status=EXEC_CANCELLED, completed_at=cls._now())
            cls._save_state(record, state)
            cls._audit(user_id, "cancelled", {"plan_id": record.id})
            return dict(state)

        if state.get("status") != EXEC_APPROVED:
            raise DebuggingExecutionDenied(
                "The repair has not been approved; a generated plan is "
                "never an approval."
            )

        if cls._plan_hash(record.plan) != state.get("plan_hash"):
            raise DebuggingExecutionDenied(
                "The plan changed since it was approved."
            )

        approved_at = state.get("approved_at")
        if approved_at:
            age = (
                datetime.now(timezone.utc)
                - datetime.fromisoformat(approved_at)
            ).total_seconds()
            if age > cls._approval_ttl():
                state.update(
                    status=EXEC_FAILED,
                    error="The approval expired before execution.",
                    completed_at=cls._now(),
                )
                cls._save_state(record, state)
                raise DebuggingExecutionDenied(
                    "The approval expired; approve the plan again."
                )

        proposal_id = state.get("proposal_id")

        action = None
        if record.run_id is not None:
            from app.services.agent_action_service import (
                AgentActionService,
                AgentActionUncertain,
            )

            try:
                action = AgentActionService.begin(
                    run_id=record.run_id,
                    task_id=None,
                    user_id=user_id,
                    action_name=cls._action_name(record.id, proposal_id),
                )
            except AgentActionUncertain as error:
                state.update(
                    status=EXEC_UNKNOWN,
                    error=str(error),
                )
                cls._save_state(record, state)
                cls._audit(user_id, "unknown", {
                    "plan_id": record.id,
                    "proposal_id": proposal_id,
                })
                raise DebuggingExecutionDenied(str(error)) from error

            if action.get("replayed"):
                state.update(
                    status=EXEC_SUCCESS,
                    applied=(action.get("result") or {}).get("applied") or [],
                    completed_at=cls._now(),
                )
                cls._save_state(record, state)
                return dict(state)

        state.update(status=EXEC_EXECUTING, error=None)
        cls._save_state(record, state)
        cls._audit(user_id, "executing", {
            "plan_id": record.id,
            "proposal_id": proposal_id,
            "idempotency_key": idempotency_key,
        })

        try:
            outcome = PatchProposalService.apply(
                proposal_id, user_id, approved=True
            )
        except Exception as error:
            state.update(
                status=EXEC_FAILED,
                error=str(error)[:MAX_ERROR_CHARS],
                completed_at=cls._now(),
            )
            cls._save_state(record, state)

            if action is not None:
                from app.services.agent_action_service import (
                    AgentActionService,
                )

                AgentActionService.complete(
                    action["action_id"], error=str(error)
                )

            cls._audit(user_id, "failed", {
                "plan_id": record.id,
                "proposal_id": proposal_id,
                "error": str(error)[:500],
            })
            raise DebuggingExecutionError(
                "The repair failed and any partial changes were rolled "
                "back."
            ) from error

        state.update(
            status=EXEC_SUCCESS,
            applied=outcome.get("applied") or [],
            completed_at=cls._now(),
        )
        cls._save_state(record, state)

        if action is not None:
            from app.services.agent_action_service import AgentActionService

            AgentActionService.complete(
                action["action_id"],
                result={
                    "proposal_id": proposal_id,
                    "applied": outcome.get("applied") or [],
                },
            )

        cls._audit(user_id, "success", {
            "plan_id": record.id,
            "proposal_id": proposal_id,
            "applied": outcome.get("applied") or [],
        })

        return dict(state)
