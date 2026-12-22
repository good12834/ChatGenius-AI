"""Multi-file automated repair (11.6.1).

Pipeline (never auto-applies anything):

1. analyze the error and gather related repository files,
2. ask the model for a structured multi-file patch set,
3. validate it against modification boundaries and an analyzed scope,
4. generate a Git-style diff,
5. apply it in a temporary workspace and run checks,
6. verify the repair (baseline vs after, regressions, original error),
7. return a reviewable result that still requires human approval.

Approval, application and rollback remain in the patch proposal lifecycle.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

from app.services.model_patch_contract import (
    MODEL_PATCH_INSTRUCTIONS,
    PatchSetContractError,
    parse_patch_set,
)
from app.services.patch_engine import PatchEngine, PatchError
from app.services.repair_verification_service import (
    RepairVerificationService,
)
from app.services.repository_service import RepositoryError, RepositoryService
from app.services.root_cause_service import RootCauseAnalyzer

logger = logging.getLogger(__name__)

MAX_REPAIR_FILES = 4
MAX_CONTEXT_CHARS = 8000
MAX_ERROR_CHARS = 6000

STATUS_REPAIRED = "repaired"
STATUS_NEEDS_REVIEW = "needs_review"
STATUS_NOT_REPAIRED = "not_repaired"
STATUS_FAILED = "failed"
STATUS_NOT_RUN = "not_run"

GenerateFn = Callable[[str], str]


@dataclass
class MultiFileRepairResult:
    status: str = STATUS_FAILED
    patches: List[Dict[str, Any]] = field(default_factory=list)
    diff: str = ""
    validation: Dict[str, Any] = field(default_factory=dict)
    checks: Dict[str, Any] = field(default_factory=dict)
    verification: Dict[str, Any] = field(default_factory=dict)
    affected_files: List[str] = field(default_factory=list)
    scope_violations: List[str] = field(default_factory=list)
    coordination: Dict[str, Any] = field(default_factory=dict)
    requires_approval: bool = True
    reason: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "status": self.status,
            "patches": self.patches,
            "diff": self.diff,
            "validation": self.validation,
            "checks": self.checks,
            "verification": self.verification,
            "affected_files": self.affected_files,
            "scope_violations": self.scope_violations,
            "coordination": self.coordination,
            "requires_approval": self.requires_approval,
            "reason": self.reason,
        }


class MultiFileRepairService:
    def __init__(
        self,
        repository_root: Optional[str],
        *,
        timeout: int = 120,
    ):
        self.repository_root = repository_root
        self.timeout = max(5, int(timeout))

    # ------------------------------------------------------------------
    def _scope(
        self,
        repository: RepositoryService,
        analysis,
    ) -> List[str]:
        """Related files: hypotheses, dependents and direct imports."""
        seeds = [
            item.get("path")
            for item in analysis.related_files
            if item.get("path")
        ]
        seeds += [
            hypothesis.file
            for hypothesis in analysis.root_causes
            if hypothesis.file
        ]
        scope = []
        for path in dict.fromkeys(seeds):
            if path not in scope:
                scope.append(path)
            item = repository.files.get(path)
            if item is None:
                continue
            for dependent in item.imported_by[:3]:
                if dependent not in scope:
                    scope.append(dependent)
            for imported in item.imports[:3]:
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

    # ------------------------------------------------------------------
    def propose(
        self,
        *,
        error_text: str,
        generate_fn: GenerateFn,
        max_files: int = MAX_REPAIR_FILES,
        test_files: Optional[List[str]] = None,
        include_full_suite: bool = False,
        expected_fix_markers: Optional[List[str]] = None,
        strict_scope: bool = True,
    ) -> MultiFileRepairResult:
        if not self.repository_root:
            return MultiFileRepairResult(
                status=STATUS_FAILED,
                reason="No repository is configured.",
            )
        if not callable(generate_fn):
            raise TypeError("generate_fn must be callable")

        result = MultiFileRepairResult()

        try:
            repository = RepositoryService(self.repository_root)
            repository.index()
        except RepositoryError as error:
            result.reason = str(error)
            return result

        analysis = RootCauseAnalyzer(self.repository_root).analyze(
            error_text
        )
        scope = self._scope(repository, analysis)
        result.affected_files = list(scope)

        context = repository.build_context(
            scope[:6], char_limit=MAX_CONTEXT_CHARS
        )

        prompt = (
            "Repair the bug across the related files. You may only change "
            "files that are part of the repository and of the analyzed "
            "scope. Never change protected files.\n\n"
            f"{MODEL_PATCH_INSTRUCTIONS}\n\n"
            f"Error:\n{error_text[:MAX_ERROR_CHARS]}\n\n"
            f"Repository context:\n{context or '(none)'}\n"
        )

        try:
            raw = generate_fn(prompt)
        except Exception:
            logger.exception("Patch generation failed")
            result.reason = "The patch generator failed."
            return result

        try:
            patch_set = parse_patch_set(
                raw, repository_root=self.repository_root
            )
        except PatchSetContractError as error:
            result.reason = f"Invalid patch set: {error}"
            return result

        if len(patch_set.files) > max_files:
            result.reason = (
                f"The patch touches more than {max_files} files."
            )
            return result

        paths = [item.path for item in patch_set.files]
        if strict_scope:
            result.scope_violations = [
                path for path in paths if not self._within(path, scope)
            ]
            if result.scope_violations:
                result.status = STATUS_NEEDS_REVIEW
                result.reason = (
                    "The patch changes files outside the analyzed scope: "
                    + ", ".join(result.scope_violations)
                )
                return result

        engine = PatchEngine(self.repository_root)
        validation = engine.validate(patch_set.to_patches())
        result.validation = validation.to_dict()
        if not validation.is_valid:
            result.reason = "The patch set is invalid."
            return result

        result.patches = [item.to_dict() for item in patch_set.files]
        result.diff = engine.diff_set(validation.patches)

        # Cross-file coordination: a patch must not leave other files with
        # imports that no longer resolve.
        from app.services.dependency_repair_service import (
            DependencyRepairService,
        )

        result.coordination = DependencyRepairService(
            self.repository_root
        ).validate_coordination(patch_set.to_patches(), scope=scope)
        if not result.coordination.get("consistent"):
            result.status = STATUS_NEEDS_REVIEW
            result.reason = (
                "The patch set is not coordinated across files: "
                + "; ".join(result.coordination.get("issues", [])[:3])
            )
            return result

        # Temporary workspace checks.
        workspace = None
        try:
            workspace = engine.apply_to_workspace(validation.patches)[
                "workspace"
            ]
            result.checks = engine.run_checks(
                workspace, timeout=self.timeout
            )
        except PatchError as error:
            result.checks = {"success": False, "error": str(error)}
        finally:
            if workspace:
                import shutil

                shutil.rmtree(workspace, ignore_errors=True)

        # Repair verification.
        patched_files = {
            item.path: item.content
            for item in patch_set.files
            if item.operation in ("create", "update")
        }

        tests = list(test_files or [])
        if not tests:
            from app.services.bug_reproduction_service import (
                BugReproductionService,
            )

            try:
                tests = BugReproductionService(
                    self.repository_root, timeout=self.timeout
                ).discover_tests(analysis)
            except Exception:
                tests = []

        if not tests and not include_full_suite:
            result.verification = {
                "status": "not_run",
                "reason": "No related tests were found.",
            }
            result.status = STATUS_NEEDS_REVIEW
            result.reason = (
                "The patch was generated but could not be verified: no "
                "related tests were found."
            )
            return result

        verification = RepairVerificationService(
            self.repository_root, timeout=self.timeout
        ).verify(
            error_text=error_text,
            test_files=tests,
            patched_files=patched_files,
            include_full_suite=include_full_suite,
            expected_fix_markers=expected_fix_markers,
        )
        result.verification = verification.to_dict()

        if verification.status == "passed":
            result.status = STATUS_REPAIRED
            result.reason = (
                "The repair passes the targeted tests with no new failures. "
                "It still requires human approval before it is applied."
            )
        elif verification.status == "failed":
            result.status = STATUS_NOT_REPAIRED
            result.reason = "The repair did not fix the failure."
        else:
            result.status = STATUS_NEEDS_REVIEW
            result.reason = (
                "The repair could not be fully verified "
                f"({verification.status})."
            )

        return result
