"""Iterative test-driven repair (11.6.3).

Coordinates: generate a patch -> run targeted tests in an isolated workspace ->
analyze the failures -> generate an improved patch, within strict bounds:

* every iteration is recorded (and persisted when a user is provided),
* patches must stay inside the approved scope and repository boundaries,
* the user's original files are never modified,
* the loop stops on success, new failures, no improvement, the iteration
  limit, a deadline or cancellation,
* the final repair still requires human approval.
"""

from __future__ import annotations

import logging
import shutil
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

from app.services.bug_reproduction_service import BugReproductionService
from app.services.model_patch_contract import (
    MODEL_PATCH_INSTRUCTIONS,
    PatchSetContractError,
    parse_patch_set,
)
from app.services.patch_engine import PatchEngine
from app.services.repair_feedback_service import RepairFeedbackService
from app.services.repair_verification_service import RepairVerificationService
from app.services.repository_service import RepositoryService
from app.services.root_cause_service import RootCauseAnalyzer

logger = logging.getLogger(__name__)

MAX_ITERATIONS = 3
MAX_CONTEXT_CHARS = 6000
MAX_ERROR_CHARS = 4000
STAGNATION_LIMIT = 2

STATUS_REPAIRED = "repaired"
STATUS_NOT_REPAIRED = "not_repaired"
STATUS_REGRESSION_INTRODUCED = "regression_introduced"
STATUS_CANCELLED = "cancelled"
STATUS_MAX_ITERATIONS = "max_iterations"
STATUS_TIMEOUT = "timeout"
STATUS_NEEDS_REVIEW = "needs_review"
STATUS_FAILED = "failed"

GenerateFn = Callable[[str], str]


@dataclass
class RepairIteration:
    iteration: int
    status: str
    failing_tests: List[str] = field(default_factory=list)
    new_failures: List[str] = field(default_factory=list)
    feedback: str = ""
    patch_count: int = 0
    duration_ms: int = 0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "iteration": self.iteration,
            "status": self.status,
            "failing_tests": list(self.failing_tests),
            "new_failures": list(self.new_failures),
            "feedback": self.feedback,
            "patch_count": self.patch_count,
            "duration_ms": self.duration_ms,
        }


@dataclass
class IterativeRepairResult:
    status: str = STATUS_FAILED
    iterations: List[RepairIteration] = field(default_factory=list)
    final_patches: List[Dict[str, Any]] = field(default_factory=list)
    final_diff: str = ""
    proposal_id: Optional[str] = None
    requires_approval: bool = True
    reason: str = ""
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "status": self.status,
            "iterations": [item.to_dict() for item in self.iterations],
            "final_patches": self.final_patches,
            "final_diff": self.final_diff,
            "proposal_id": self.proposal_id,
            "requires_approval": self.requires_approval,
            "reason": self.reason,
            "metadata": self.metadata,
        }


class IterativeRepairService:
    def __init__(
        self,
        repository_root: Optional[str],
        *,
        max_iterations: int = MAX_ITERATIONS,
        check_timeout: int = 60,
        deadline_seconds: int = 300,
    ):
        self.repository_root = repository_root
        self.max_iterations = max(1, min(5, int(max_iterations)))
        self.check_timeout = max(5, int(check_timeout))
        self.deadline_seconds = max(10, int(deadline_seconds))

    # ------------------------------------------------------------------
    @staticmethod
    def _within(path: str, scope: List[str]) -> bool:
        return any(
            path == item or path.startswith(item.rstrip("/") + "/")
            for item in scope
        )

    def _persist(
        self,
        item: RepairIteration,
        *,
        user_id: Optional[int],
        plan_id: Optional[int],
        session_id: Optional[int] = None,
    ) -> None:
        if user_id is None:
            return
        try:
            from app.models import RepairIterationRecord
            from extensions import db

            db.session.add(RepairIterationRecord(
                user_id=user_id,
                plan_id=plan_id,
                session_id=session_id,
                iteration=item.iteration,
                status=item.status,
                failing_tests=item.failing_tests,
                new_failures=item.new_failures,
                feedback=item.feedback[:4000],
                patch_count=item.patch_count,
                duration_ms=item.duration_ms,
            ))
            db.session.commit()
        except Exception:
            logger.warning("Could not persist the iteration", exc_info=True)
            try:
                from extensions import db

                db.session.rollback()
            except Exception:
                pass

    @staticmethod
    def _prompt(
        error_text: str,
        plan_data: Optional[Dict[str, Any]],
        context: str,
        hint: str,
        iteration: int,
    ) -> str:
        steps = []
        for strategy in (plan_data or {}).get("strategies") or []:
            steps.append(f"Strategy: {strategy.get('title')}")
            for step in strategy.get("steps") or []:
                steps.append(f"  {step.get('order')}. {step.get('action')}")

        return (
            f"Iteration {iteration}: repair the bug. "
            "Return a complete patch set for the affected files.\n\n"
            f"{MODEL_PATCH_INSTRUCTIONS}\n\n"
            f"Error:\n{error_text[:MAX_ERROR_CHARS]}\n\n"
            + (f"Debugging plan:\n" + "\n".join(steps) + "\n\n" if steps else "")
            + (
                f"Feedback from the previous test run:\n{hint}\n\n"
                if hint
                else ""
            )
            + f"Repository context:\n{context or '(none)'}\n"
        )

    # ------------------------------------------------------------------
    def run(
        self,
        *,
        error_text: str,
        generate_fn: GenerateFn,
        test_files: Optional[List[str]] = None,
        approved_scope: Optional[List[str]] = None,
        plan: Optional[Dict[str, Any]] = None,
        cancel_event=None,
        user_id: Optional[int] = None,
        plan_id: Optional[int] = None,
        start_iteration: int = 1,
        initial_hint: str = "",
        regression_test_files: Optional[List[str]] = None,
        session_id: Optional[int] = None,
        on_iteration: Optional[Callable[[RepairIteration], None]] = None,
    ) -> IterativeRepairResult:
        if not callable(generate_fn):
            raise TypeError("generate_fn must be callable")

        started = time.perf_counter()
        result = IterativeRepairResult()

        if not self.repository_root:
            result.reason = "No repository is configured."
            return result

        repository = RepositoryService(self.repository_root)
        repository.index()

        analysis = RootCauseAnalyzer(self.repository_root).analyze(
            error_text
        )

        scope = list(approved_scope or [])
        if not scope:
            for strategy in (plan or {}).get("strategies") or []:
                for path in strategy.get("affected_files") or []:
                    if path not in scope:
                        scope.append(path)
        if not scope:
            scope = [
                item.get("path")
                for item in analysis.related_files
                if item.get("path")
            ]
        if not scope:
            result.status = STATUS_NEEDS_REVIEW
            result.reason = "No repair scope could be determined."
            return result

        tests = list(test_files or [])
        if not tests:
            tests = BugReproductionService(
                self.repository_root, timeout=self.check_timeout
            ).discover_tests(analysis)
        if not tests:
            result.status = STATUS_NEEDS_REVIEW
            result.reason = "No related tests were found."
            return result

        context = repository.build_context(
            scope[:6], char_limit=MAX_CONTEXT_CHARS
        )

        verifier = RepairVerificationService(
            self.repository_root, timeout=self.check_timeout
        )

        baseline_workspace = verifier.copy_workspace(repository)
        try:
            baseline = verifier.run_tests(
                baseline_workspace, tests, timeout=self.check_timeout
            )
            baseline_regression = (
                verifier.run_tests(
                    baseline_workspace,
                    regression_test_files,
                    timeout=self.check_timeout,
                )
                if regression_test_files
                else None
            )
        finally:
            shutil.rmtree(baseline_workspace, ignore_errors=True)

        result.metadata = {
            "scope": scope,
            "test_files": tests,
            "regression_test_files": list(regression_test_files or []),
            "baseline_status": baseline.status,
            "baseline_failures": baseline.failed_tests,
            "baseline_regression_failures": (
                baseline_regression.failed_tests
                if baseline_regression is not None
                else []
            ),
        }

        if baseline.status == "passed":
            result.status = STATUS_NEEDS_REVIEW
            result.reason = (
                "The related tests already pass; there is nothing to repair."
            )
            return result

        previous_count = max(1, len(baseline.failed_tests))
        stagnant = 0
        hint = initial_hint or ""
        last_payloads: List[Dict[str, Any]] = []
        last_diff = ""
        cancelled = False

        for iteration in range(
            max(1, int(start_iteration)), self.max_iterations + 1
        ):
            if cancel_event is not None and cancel_event.is_set():
                cancelled = True
                break
            if time.perf_counter() - started > self.deadline_seconds:
                result.status = STATUS_TIMEOUT
                result.reason = "The repair deadline expired."
                break

            iteration_started = time.perf_counter()
            prompt = self._prompt(
                error_text, plan, context, hint, iteration
            )

            try:
                raw = generate_fn(prompt)
            except Exception:
                logger.exception("Repair generation failed")
                result.status = STATUS_FAILED
                result.reason = "The patch generator failed."
                break

            try:
                patch_set = parse_patch_set(
                    raw, repository_root=self.repository_root
                )
            except PatchSetContractError as error:
                item = RepairIteration(
                    iteration=iteration,
                    status="invalid_patch",
                    feedback=str(error)[:1000],
                    duration_ms=int(
                        (time.perf_counter() - iteration_started) * 1000
                    ),
                )
                result.iterations.append(item)
                self._persist(item, user_id=user_id, plan_id=plan_id, session_id=session_id)
                result.status = STATUS_NEEDS_REVIEW
                result.reason = "The model returned an invalid patch set."
                break

            paths = [file.path for file in patch_set.files]
            outside = [
                path for path in paths if not self._within(path, scope)
            ]
            if outside:
                item = RepairIteration(
                    iteration=iteration,
                    status="out_of_scope",
                    feedback="Out of scope: " + ", ".join(outside),
                    patch_count=len(paths),
                    duration_ms=int(
                        (time.perf_counter() - iteration_started) * 1000
                    ),
                )
                result.iterations.append(item)
                self._persist(item, user_id=user_id, plan_id=plan_id, session_id=session_id)
                result.status = STATUS_NEEDS_REVIEW
                result.reason = (
                    "The patch changed files outside the approved scope."
                )
                break

            engine = PatchEngine(self.repository_root)
            validation = engine.validate(patch_set.to_patches())
            if not validation.is_valid:
                item = RepairIteration(
                    iteration=iteration,
                    status="invalid_patch",
                    feedback="; ".join(validation.errors)[:1000],
                    patch_count=len(paths),
                    duration_ms=int(
                        (time.perf_counter() - iteration_started) * 1000
                    ),
                )
                result.iterations.append(item)
                self._persist(item, user_id=user_id, plan_id=plan_id, session_id=session_id)
                result.status = STATUS_NEEDS_REVIEW
                result.reason = "The patch set failed validation."
                break

            last_payloads = patch_set.to_patches()
            last_diff = engine.diff_set(validation.patches)

            iteration_workspace = verifier.copy_workspace(repository)
            try:
                verifier.apply_files(
                    iteration_workspace,
                    {
                        file.path: file.content or ""
                        for file in patch_set.files
                        if file.operation in ("create", "update")
                    },
                )
                check = verifier.run_tests(
                    iteration_workspace, tests, timeout=self.check_timeout
                )
                regression_check = (
                    verifier.run_tests(
                        iteration_workspace,
                        regression_test_files,
                        timeout=self.check_timeout,
                    )
                    if regression_test_files and check.status == "passed"
                    else None
                )
            finally:
                shutil.rmtree(iteration_workspace, ignore_errors=True)

            feedback = RepairFeedbackService.analyze(
                check.to_dict(), baseline_failures=baseline.failed_tests
            )

            regression_feedback = (
                RepairFeedbackService.analyze(
                    regression_check.to_dict(),
                    baseline_failures=(
                        baseline_regression.failed_tests
                        if baseline_regression is not None
                        else []
                    ),
                )
                if regression_check is not None
                else None
            )

            item_status = feedback.status
            item_new_failures = list(feedback.new_failures)
            item_feedback = f"{feedback.summary} {feedback.prompt_hint}".strip()
            regression_introduced = False

            if (
                regression_feedback is not None
                and regression_feedback.status != "passed"
            ):
                if regression_feedback.new_failures:
                    regression_introduced = True
                    item_status = "regression"
                    item_new_failures = regression_feedback.new_failures
                    item_feedback = (
                        "The targeted tests pass but the repair introduced "
                        "regressions: "
                        + ", ".join(regression_feedback.new_failures[:5])
                    )
                else:
                    item_feedback += (
                        " (The regression suite has pre-existing failures"
                        " only.)"
                    )

            item = RepairIteration(
                iteration=iteration,
                status=item_status,
                failing_tests=feedback.failing_tests,
                new_failures=item_new_failures,
                feedback=item_feedback,
                patch_count=len(paths),
                duration_ms=int(
                    (time.perf_counter() - iteration_started) * 1000
                ),
            )
            result.iterations.append(item)
            self._persist(
                item,
                user_id=user_id,
                plan_id=plan_id,
                session_id=session_id,
            )

            if on_iteration is not None:
                try:
                    on_iteration(item)
                except Exception:
                    logger.warning(
                        "Iteration callback failed", exc_info=True
                    )

            if regression_introduced:
                result.status = STATUS_REGRESSION_INTRODUCED
                result.reason = (
                    "The repair fixed the target but introduced regressions: "
                    + ", ".join(item_new_failures[:5])
                    + ". It is not reported as repaired."
                )
                break

            hint = (
                f"{feedback.prompt_hint}\n"
                f"{feedback.output_excerpt[-800:]}"
            ).strip()

            if feedback.status == "passed":
                result.status = STATUS_REPAIRED
                result.reason = (
                    "The repair passes the targeted tests; it still "
                    "requires human approval before it is applied."
                )
                break

            if feedback.new_failures:
                result.status = STATUS_NOT_REPAIRED
                result.reason = "The repair introduced new failures."
                break

            failing_count = len(feedback.failing_tests)
            if failing_count >= previous_count:
                stagnant += 1
            else:
                stagnant = 0
            previous_count = max(1, failing_count)

            if stagnant >= STAGNATION_LIMIT:
                result.status = STATUS_NOT_REPAIRED
                result.reason = "No safe improvement was made."
                break
        else:
            result.status = STATUS_MAX_ITERATIONS
            result.reason = (
                "The maximum number of repair iterations was reached."
            )

        if cancelled:
            result.status = STATUS_CANCELLED
            result.reason = "The repair was cancelled."

        result.final_patches = last_payloads
        result.final_diff = last_diff

        # Store a proposal for human approval; never apply it here.
        if (
            result.status == STATUS_REPAIRED
            and user_id is not None
            and last_payloads
        ):
            try:
                from app.services.patch_proposal_service import (
                    PatchProposalService,
                )

                outcome = PatchProposalService.create(
                    user_id=user_id,
                    repository_root=self.repository_root,
                    patches=last_payloads,
                )
                if outcome.get("success"):
                    result.proposal_id = outcome["proposal"]["proposal_id"]
            except Exception:
                logger.warning(
                    "Could not store the repair proposal", exc_info=True
                )

        return result
