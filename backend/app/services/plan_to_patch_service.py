"""Plan-to-patch generation (11.6.2).

Turns a debugging plan into a reviewable multi-file patch proposal:

1. interpret the plan (a plan without sufficient evidence is refused),
2. gather bounded repository context for the plan's affected files,
3. ask the model for a structured patch set,
4. validate paths, conflicts and modification boundaries,
5. link every patch file to the plan steps that motivated it,
6. return a diff preview,
7. never execute anything: human approval happens in the proposal API,
8. persist the proposal/plan relationship and reuse it on repeat calls.
"""

from __future__ import annotations

import hashlib
import logging
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Union

from app.services.debugging_plan_service import DebuggingPlan
from app.services.model_patch_contract import (
    MODEL_PATCH_INSTRUCTIONS,
    PatchSetContractError,
    parse_patch_set,
)
from app.services.patch_engine import PatchEngine
from app.services.repository_service import RepositoryService

logger = logging.getLogger(__name__)

MAX_CONTEXT_CHARS = 8000
MAX_ERROR_CHARS = 4000

STATUS_PREPARED = "prepared"
STATUS_NEEDS_EVIDENCE = "needs_evidence"
STATUS_NEEDS_REVIEW = "needs_review"
STATUS_FAILED = "failed"

GenerateFn = Callable[[str], str]


@dataclass
class PlanToPatchResult:
    status: str = STATUS_FAILED
    proposal_id: Optional[str] = None
    reused: bool = False
    patches: List[Dict[str, Any]] = field(default_factory=list)
    diff: str = ""
    traceability: List[Dict[str, Any]] = field(default_factory=list)
    scope_violations: List[str] = field(default_factory=list)
    requires_approval: bool = True
    reason: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "status": self.status,
            "proposal_id": self.proposal_id,
            "reused": self.reused,
            "patches": self.patches,
            "diff": self.diff,
            "traceability": self.traceability,
            "scope_violations": self.scope_violations,
            "requires_approval": self.requires_approval,
            "reason": self.reason,
        }


class PlanToPatchService:
    def __init__(self, repository_root: Optional[str]):
        self.repository_root = repository_root

    # ------------------------------------------------------------------
    @staticmethod
    def _plan_dict(
        plan: Union[DebuggingPlan, Dict[str, Any]]
    ) -> Dict[str, Any]:
        if isinstance(plan, DebuggingPlan):
            return plan.to_dict()
        if isinstance(plan, dict):
            return plan
        raise TypeError("A debugging plan is required.")

    @staticmethod
    def _plan_hash(plan_data: Dict[str, Any]) -> str:
        payload = (
            f"{plan_data.get('root_cause_id')}|"
            + "|".join(
                item.get("title") or ""
                for item in plan_data.get("strategies") or []
            )
        )
        return hashlib.sha1(payload.encode("utf-8")).hexdigest()[:16]

    @staticmethod
    def _strategy_files(plan_data: Dict[str, Any]) -> List[str]:
        files: List[str] = []
        for strategy in plan_data.get("strategies") or []:
            for path in strategy.get("affected_files") or []:
                if path and path not in files:
                    files.append(path)
        return files

    def _scope(self, repository: RepositoryService, files: List[str]):
        scope: List[str] = []
        for path in files:
            if path not in scope:
                scope.append(path)
            item = repository.files.get(path)
            if item is None:
                continue
            for dependent in item.imported_by[:2]:
                if dependent not in scope:
                    scope.append(dependent)
            for imported in item.imports[:2]:
                target = repository._find_module(imported)
                if target is not None and target.path not in scope:
                    scope.append(target.path)
        return scope

    @staticmethod
    def _within(path: str, allowed: List[str]) -> bool:
        return any(
            path == item or path.startswith(item.rstrip("/") + "/")
            for item in allowed
        )

    @staticmethod
    def _trace(
        plan_data: Dict[str, Any], paths: List[str]
    ) -> List[Dict[str, Any]]:
        trace = []
        for path in paths:
            links = []
            for strategy in plan_data.get("strategies") or []:
                for step in strategy.get("steps") or []:
                    target = str(step.get("target") or "")
                    if target and (
                        target == path
                        or target.startswith(path + ":")
                        or path.startswith(target.split(":")[0])
                    ):
                        links.append({
                            "strategy": strategy.get("title"),
                            "order": step.get("order"),
                            "kind": step.get("kind"),
                            "requires_approval": step.get(
                                "requires_approval"
                            ),
                        })
            trace.append({
                "path": path,
                "steps": links,
                "linked": bool(links),
            })
        return trace

    # ------------------------------------------------------------------
    def generate(
        self,
        plan: Union[DebuggingPlan, Dict[str, Any]],
        *,
        error_text: str,
        generate_fn: GenerateFn,
        user_id: Optional[int] = None,
        plan_id: Optional[int] = None,
        max_files: int = 4,
    ) -> PlanToPatchResult:
        if not callable(generate_fn):
            raise TypeError("generate_fn must be callable")
        if not self.repository_root:
            return PlanToPatchResult(
                status=STATUS_FAILED,
                reason="No repository is configured.",
            )

        plan_data = self._plan_dict(plan)
        result = PlanToPatchResult()

        # 1. Plan interpretation: refuse to guess without evidence.
        if plan_data.get("status") == "needs_evidence":
            result.status = STATUS_NEEDS_EVIDENCE
            result.reason = (
                "The plan has insufficient evidence; reproduce the bug "
                "before generating a repair."
            )
            return result

        strategies = plan_data.get("strategies") or []
        if not strategies or not self._strategy_files(plan_data):
            result.status = STATUS_NEEDS_EVIDENCE
            result.reason = "The plan has no strategy with affected files."
            return result

        plan_hash = self._plan_hash(plan_data)

        # 8. Persistence/idempotency: reuse the stored pending proposal.
        if plan_id is not None and user_id is not None:
            from app.models import DebuggingPlanRecord
            from app.services.patch_proposal_service import (
                PatchProposalService,
            )

            record = DebuggingPlanRecord.query.filter_by(
                id=plan_id, user_id=user_id
            ).first()
            if record is None:
                return PlanToPatchResult(
                    status=STATUS_FAILED,
                    reason="Debugging plan not found.",
                )
            stored = (record.plan or {}).get("patch_proposal") or {}
            if stored.get("plan_hash") == plan_hash and stored.get(
                "proposal_id"
            ):
                existing = PatchProposalService.get(
                    stored["proposal_id"], user_id
                )
                if existing is not None and existing.status == "pending":
                    result.status = STATUS_PREPARED
                    result.proposal_id = existing.proposal_id
                    result.reused = True
                    result.patches = existing.to_dict().get("files") or []
                    result.diff = existing.diff
                    result.traceability = stored.get("traceability") or []
                    result.reason = "Reused the existing pending proposal."
                    return result

        # 2. Context collection.
        try:
            repository = RepositoryService(self.repository_root)
            repository.index()
        except Exception as error:
            result.reason = str(error)
            return result

        scope = self._scope(repository, self._strategy_files(plan_data))
        context = repository.build_context(
            scope[:6], char_limit=MAX_CONTEXT_CHARS
        )

        steps_text = []
        for strategy in strategies[:3]:
            steps_text.append(f"Strategy: {strategy.get('title')}")
            for step in strategy.get("steps") or []:
                steps_text.append(
                    f"  {step.get('order')}. {step.get('action')} "
                    f"[{step.get('kind')}]"
                )

        # 3. Patch generation.
        prompt = (
            "Repair the bug described by this debugging plan. Change only "
            "the files in the analyzed scope and never protected files.\n\n"
            f"{MODEL_PATCH_INSTRUCTIONS}\n\n"
            f"Error:\n{error_text[:MAX_ERROR_CHARS]}\n\n"
            f"Debugging plan:\n" + "\n".join(steps_text) + "\n\n"
            f"Analyzed scope: {', '.join(scope)}\n\n"
            f"Repository context:\n{context or '(none)'}\n"
        )

        try:
            raw = generate_fn(prompt)
        except Exception:
            logger.exception("Plan-to-patch generation failed")
            result.reason = "The patch generator failed."
            return result

        # 4. Validation.
        try:
            patch_set = parse_patch_set(
                raw, repository_root=self.repository_root
            )
        except PatchSetContractError as error:
            result.reason = f"Invalid patch set: {error}"
            return result

        if len(patch_set.files) > max_files:
            result.reason = f"The patch touches more than {max_files} files."
            return result

        paths = [item.path for item in patch_set.files]
        result.scope_violations = [
            path for path in paths if not self._within(path, scope)
        ]
        if result.scope_violations:
            result.status = STATUS_NEEDS_REVIEW
            result.reason = (
                "The patch changes files outside the approved scope: "
                + ", ".join(result.scope_violations)
            )
            return result

        engine = PatchEngine(self.repository_root)
        validation = engine.validate(patch_set.to_patches())
        if not validation.is_valid:
            result.reason = "; ".join(validation.errors)
            return result

        # 5-6. Traceability and preview.
        result.patches = [item.to_dict() for item in patch_set.files]
        result.diff = engine.diff_set(validation.patches)
        result.traceability = self._trace(plan_data, paths)

        # Persist the proposal (never executed here).
        if user_id is None:
            result.status = STATUS_NEEDS_REVIEW
            result.reason = (
                "A user is required to store the proposal for approval."
            )
            return result

        from app.services.patch_proposal_service import (
            PatchProposalService,
        )

        outcome = PatchProposalService.create(
            user_id=user_id,
            repository_root=self.repository_root,
            patches=patch_set.to_patches(),
        )
        if not outcome.get("success"):
            result.reason = "The proposal could not be stored."
            return result

        proposal = outcome["proposal"]
        result.proposal_id = proposal["proposal_id"]
        result.status = STATUS_PREPARED
        result.reason = (
            "The proposal is ready for review; it has not been applied."
        )

        if plan_id is not None:
            try:
                from app.models import DebuggingPlanRecord
                from extensions import db

                record = DebuggingPlanRecord.query.filter_by(
                    id=plan_id, user_id=user_id
                ).first()
                if record is not None:
                    stored_plan = dict(record.plan or {})
                    stored_plan["patch_proposal"] = {
                        "proposal_id": result.proposal_id,
                        "plan_hash": plan_hash,
                        "traceability": result.traceability,
                        "status": "pending",
                    }
                    record.plan = stored_plan
                    db.session.commit()
            except Exception:
                logger.warning("Could not link the proposal", exc_info=True)

        return result
