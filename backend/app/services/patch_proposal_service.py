"""Reviewable patch proposals: preview, approve, apply and roll back.

Proposals are held in-process (owner-scoped, bounded, expiring) while a user
reviews a diff. Approval is explicit and the patch engine re-validates the
files at apply time, so a stale proposal cannot overwrite newer changes.
"""

from __future__ import annotations

import logging
import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from app.services.patch_engine import FilePatch, PatchEngine, PatchError

logger = logging.getLogger(__name__)

DEFAULT_TTL_SECONDS = 3600
MAX_PROPOSALS_PER_USER = 10

PROPOSAL_PENDING = "pending"
PROPOSAL_APPLIED = "applied"
PROPOSAL_ROLLED_BACK = "rolled_back"


@dataclass
class PatchProposal:
    proposal_id: str
    user_id: int
    repository_root: str
    patches: List[Dict[str, Any]]
    diff: str = ""
    created_at: float = field(default_factory=time.time)
    status: str = PROPOSAL_PENDING
    validation: Dict[str, Any] = field(
        default_factory=lambda: {"status": "passed"}
    )
    checks: Dict[str, Any] = field(
        default_factory=lambda: {
            "status": "not_run",
            "tests": {"status": "not_run"},
            "lint": {"status": "not_run"},
        }
    )
    application: Optional[Dict[str, Any]] = field(
        default=None, repr=False
    )

    def to_dict(self, *, include_diff: bool = True) -> Dict[str, Any]:
        payload = {
            "proposal_id": self.proposal_id,
            "status": self.status,
            "created_at": self.created_at,
            "files": [
                {
                    "path": patch.get("path"),
                    "operation": patch.get("operation", "update"),
                }
                for patch in self.patches
            ],
            "file_count": len(self.patches),
            "validation": dict(self.validation),
            "checks": dict(self.checks),
        }
        if include_diff:
            payload["diff"] = self.diff
        return payload


class PatchProposalService:
    _lock = threading.RLock()
    _proposals: Dict[str, PatchProposal] = {}

    @classmethod
    def _cleanup(cls, ttl_seconds: int = DEFAULT_TTL_SECONDS) -> None:
        now = time.time()
        with cls._lock:
            for proposal_id, proposal in list(cls._proposals.items()):
                if now - proposal.created_at > ttl_seconds:
                    cls._proposals.pop(proposal_id, None)

    @staticmethod
    def _normalize_checks(
        raw: Optional[Dict[str, Any]], executed: bool
    ) -> Dict[str, Any]:
        """Explicit statuses: not_run, passed, failed, error, timed_out."""
        if not executed or raw is None:
            return {
                "status": "not_run",
                "tests": {"status": "not_run"},
                "lint": {"status": "not_run"},
            }

        compile_failures = raw.get("compile_failures") or []
        lint = {
            "status": "failed" if compile_failures else "passed",
            "errors": len(compile_failures),
            "failures": compile_failures[:10],
        }

        tests_raw = raw.get("tests")
        if tests_raw is None:
            tests = {"status": "not_run"}
        elif tests_raw.get("timed_out"):
            tests = {
                "status": "timed_out",
                "output": str(tests_raw.get("output") or "")[:4000],
            }
        elif tests_raw.get("success"):
            tests = {
                "status": "passed",
                "output": str(tests_raw.get("output") or "")[:4000],
                "test_files": tests_raw.get("test_files") or [],
            }
        else:
            tests = {
                "status": "failed",
                "exit_code": tests_raw.get("exit_code"),
                "output": str(tests_raw.get("output") or "")[:4000],
                "test_files": tests_raw.get("test_files") or [],
            }

        if tests["status"] == "timed_out":
            overall = "timed_out"
        elif lint["status"] == "failed" or tests["status"] == "failed":
            overall = "failed"
        elif tests["status"] == "passed" and lint["status"] == "passed":
            overall = "passed"
        else:
            # Nothing proved the change works: never report success here.
            overall = "not_run"

        return {"status": overall, "tests": tests, "lint": lint}

    @classmethod
    def create(
        cls,
        *,
        user_id: int,
        repository_root: str,
        patches: List[Dict[str, Any]],
        conversation_id: Optional[int] = None,
        run_checks: bool = False,
        check_timeout: int = 60,
    ) -> Dict[str, Any]:
        cls._cleanup()

        engine = PatchEngine(repository_root)
        validation = engine.validate(patches)
        if not validation.is_valid:
            return {
                "success": False,
                "errors": list(validation.errors),
                "warnings": list(validation.warnings),
            }

        diff = engine.diff_set(validation.patches)

        checks = cls._normalize_checks(None, False)
        if run_checks:
            workspace = None
            try:
                workspace_outcome = engine.apply_to_workspace(
                    validation.patches
                )
                workspace = workspace_outcome["workspace"]
                raw_checks = engine.run_checks(
                    workspace,
                    timeout=max(5, min(120, int(check_timeout))),
                )
                checks = cls._normalize_checks(raw_checks, True)
            except Exception:
                logger.warning(
                    "Workspace checks could not run", exc_info=True
                )
                checks = {
                    "status": "error",
                    "tests": {"status": "error"},
                    "lint": {"status": "error"},
                }
            finally:
                if workspace:
                    import shutil

                    shutil.rmtree(workspace, ignore_errors=True)

        with cls._lock:
            owned = [
                item
                for item in cls._proposals.values()
                if item.user_id == user_id
            ]
            if len(owned) >= MAX_PROPOSALS_PER_USER:
                oldest = min(owned, key=lambda item: item.created_at)
                cls._proposals.pop(oldest.proposal_id, None)

            proposal = PatchProposal(
                proposal_id=f"pp_{uuid.uuid4().hex[:12]}",
                user_id=user_id,
                repository_root=repository_root,
                patches=[
                    {
                        "path": patch.path,
                        "operation": patch.operation,
                        "content": patch.content,
                        "expected_sha256": patch.expected_sha256,
                    }
                    for patch in validation.patches
                ],
                diff=diff,
                validation={"status": "passed"},
                checks=checks,
            )
            cls._proposals[proposal.proposal_id] = proposal

        return {
            "success": True,
            "proposal": proposal.to_dict(),
            "warnings": list(validation.warnings),
            "conversation_id": conversation_id,
        }

    @classmethod
    def get(
        cls, proposal_id: str, user_id: int
    ) -> Optional[PatchProposal]:
        with cls._lock:
            proposal = cls._proposals.get(str(proposal_id or ""))
        if proposal is None or proposal.user_id != user_id:
            return None
        return proposal

    @classmethod
    def apply(
        cls,
        proposal_id: str,
        user_id: int,
        *,
        approved: bool = False,
    ) -> Dict[str, Any]:
        proposal = cls.get(proposal_id, user_id)
        if proposal is None:
            raise LookupError("Patch proposal not found.")
        if proposal.status != PROPOSAL_PENDING:
            raise PatchError(
                f"The proposal is already {proposal.status}."
            )
        if approved is not True:
            raise PatchError(
                "Applying a patch proposal requires explicit approval."
            )

        engine = PatchEngine(proposal.repository_root)
        application = engine.apply(
            [
                FilePatch.from_dict(patch)
                for patch in proposal.patches
            ],
            approved=True,
        )

        proposal.application = application
        proposal.status = PROPOSAL_APPLIED

        return {
            "success": True,
            "proposal": proposal.to_dict(include_diff=False),
            "applied": application["applied"],
        }

    @classmethod
    def rollback(
        cls, proposal_id: str, user_id: int
    ) -> Dict[str, Any]:
        proposal = cls.get(proposal_id, user_id)
        if proposal is None:
            raise LookupError("Patch proposal not found.")
        if proposal.status != PROPOSAL_APPLIED or not proposal.application:
            raise PatchError("Only applied proposals can be rolled back.")

        engine = PatchEngine(proposal.repository_root)
        restored = engine.rollback(proposal.application)

        proposal.status = PROPOSAL_ROLLED_BACK

        return {
            "success": True,
            "proposal": proposal.to_dict(include_diff=False),
            "restored": restored,
        }

    @classmethod
    def reset(cls) -> None:
        with cls._lock:
            cls._proposals.clear()
