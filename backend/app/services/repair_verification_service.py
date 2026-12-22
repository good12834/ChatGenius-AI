"""Regression and repair verification (11.5.6).

Runs the related tests before and after a repair in temporary workspaces,
classifies failures (new vs pre-existing vs fixed), checks that the intended
fix is present and that the original error no longer occurs, and reports an
honest final status:

``passed``       targeted tests pass, no new failures, original error gone
``partial``      targeted tests pass but pre-existing failures remain
``failed``       a targeted test fails or a regression was introduced
``inconclusive`` tests timed out, could not be judged, or the fix is unverified
``not_run``      nothing was executed

Only pytest runs inside a bounded temporary workspace copy.
"""

from __future__ import annotations

import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from app.services.root_cause_service import RootCauseAnalyzer
from app.services.repository_service import RepositoryError, RepositoryService

logger = logging.getLogger(__name__)

MAX_WORKSPACE_BYTES = 50 * 1024 * 1024
DEFAULT_TIMEOUT = 120
MAX_OUTPUT_CHARS = 8000
MAX_EVIDENCE_CHARS = 2000

STATUS_PASSED = "passed"
STATUS_FAILED = "failed"
STATUS_PARTIAL = "partial"
STATUS_INCONCLUSIVE = "inconclusive"
STATUS_NOT_RUN = "not_run"

_CHECK_RUN = "run"
_CHECK_PASSED = "passed"
_CHECK_FAILED = "failed"
_CHECK_TIMED_OUT = "timed_out"
_CHECK_ERROR = "error"

_FAILED_TEST = re.compile(r"^FAILED\s+(\S+)", re.MULTILINE)
_PASSED_COUNT = re.compile(r"(\d+) passed")
_FAILED_COUNT = re.compile(r"(\d+) failed")


@dataclass
class CheckRun:
    command: List[str] = field(default_factory=list)
    exit_code: Optional[int] = None
    timed_out: bool = False
    duration_ms: int = 0
    status: str = _CHECK_RUN
    output_excerpt: str = ""
    failed_tests: List[str] = field(default_factory=list)
    passed_count: int = 0
    failed_count: int = 0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "command": list(self.command),
            "exit_code": self.exit_code,
            "timed_out": self.timed_out,
            "duration_ms": self.duration_ms,
            "status": self.status,
            "output_excerpt": self.output_excerpt,
            "failed_tests": list(self.failed_tests),
            "passed_count": self.passed_count,
            "failed_count": self.failed_count,
        }


@dataclass
class RepairVerification:
    status: str = STATUS_NOT_RUN
    targeted: Optional[CheckRun] = None
    regression: Optional[CheckRun] = None
    baseline_targeted: Optional[CheckRun] = None
    baseline_regression: Optional[CheckRun] = None
    new_failures: List[str] = field(default_factory=list)
    preexisting_failures: List[str] = field(default_factory=list)
    fixed_tests: List[str] = field(default_factory=list)
    original_error_in_baseline: bool = False
    original_error_after: bool = False
    patch_verified: Optional[bool] = None
    affected_files: List[str] = field(default_factory=list)
    plan_id: Optional[int] = None
    proposal_id: Optional[str] = None
    approval_user_id: Optional[int] = None
    execution_status: Optional[str] = None
    reason: str = ""
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "status": self.status,
            "reason": self.reason,
            "targeted": self.targeted.to_dict() if self.targeted else None,
            "regression": (
                self.regression.to_dict() if self.regression else None
            ),
            "baseline_targeted": (
                self.baseline_targeted.to_dict()
                if self.baseline_targeted
                else None
            ),
            "baseline_regression": (
                self.baseline_regression.to_dict()
                if self.baseline_regression
                else None
            ),
            "new_failures": list(self.new_failures),
            "preexisting_failures": list(self.preexisting_failures),
            "fixed_tests": list(self.fixed_tests),
            "original_error_in_baseline": self.original_error_in_baseline,
            "original_error_after": self.original_error_after,
            "patch_verified": self.patch_verified,
            "affected_files": list(self.affected_files),
            "plan_id": self.plan_id,
            "proposal_id": self.proposal_id,
            "approval_user_id": self.approval_user_id,
            "execution_status": self.execution_status,
            "metadata": dict(self.metadata),
        }


class RepairVerificationService:
    def __init__(
        self,
        repository_root: Optional[str] = None,
        *,
        timeout: int = DEFAULT_TIMEOUT,
    ):
        self.repository_root = repository_root
        self.timeout = max(1, int(timeout))

    # ------------------------------------------------------------------
    # Workspace
    # ------------------------------------------------------------------
    @staticmethod
    def copy_workspace(repository: RepositoryService) -> str:
        workspace = tempfile.mkdtemp(prefix="cg_verify_ws_")
        total = 0
        for relative, item in repository.files.items():
            if total + item.size_bytes > MAX_WORKSPACE_BYTES:
                break
            target = os.path.join(
                workspace, relative.replace("/", os.sep)
            )
            os.makedirs(os.path.dirname(target), exist_ok=True)
            shutil.copy2(item.absolute_path, target)
            total += item.size_bytes
        return workspace

    @staticmethod
    def apply_files(
        workspace: str, patched_files: Dict[str, str]
    ) -> None:
        root = os.path.realpath(workspace)
        for relative, content in (patched_files or {}).items():
            target = os.path.realpath(
                os.path.join(workspace, relative.replace("/", os.sep))
            )
            if os.path.commonpath([root, target]) != root:
                raise ValueError(
                    f"{relative}: escapes the verification workspace."
                )
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with open(target, "w", encoding="utf-8") as handle:
                handle.write(content or "")

    # ------------------------------------------------------------------
    # Execution
    # ------------------------------------------------------------------
    def run_tests(
        self,
        workspace: str,
        test_files: List[str],
        *,
        timeout: Optional[int] = None,
    ) -> CheckRun:
        from app.services.code_execution_service import (
            CodeExecutionService,
        )

        command = [sys.executable, "-m", "pytest", "-q", *test_files]
        started = time.perf_counter()
        result = CheckRun(command=command)

        try:
            completed = subprocess.run(
                command,
                cwd=workspace,
                env=CodeExecutionService.sanitized_env(),
                capture_output=True,
                text=True,
                timeout=max(1, int(timeout or self.timeout)),
                stdin=subprocess.DEVNULL,
            )
            result.exit_code = completed.returncode
            output = (
                (completed.stdout or "") + (completed.stderr or "")
            )[:MAX_OUTPUT_CHARS]
        except subprocess.TimeoutExpired as error:
            result.timed_out = True
            result.status = _CHECK_TIMED_OUT
            output = (
                str(error.stdout or "") + str(error.stderr or "")
            )[:MAX_OUTPUT_CHARS]
        except Exception:
            logger.warning("Verification run failed", exc_info=True)
            result.status = _CHECK_ERROR
            output = ""
        finally:
            result.duration_ms = int(
                (time.perf_counter() - started) * 1000
            )

        result.output_excerpt = output[-MAX_EVIDENCE_CHARS:]
        result.failed_tests = list(dict.fromkeys(
            _FAILED_TEST.findall(output)
        ))
        passed = _PASSED_COUNT.search(output)
        failed = _FAILED_COUNT.search(output)
        result.passed_count = int(passed.group(1)) if passed else 0
        result.failed_count = int(failed.group(1)) if failed else 0

        if result.status != _CHECK_TIMED_OUT and result.status != _CHECK_ERROR:
            result.status = (
                _CHECK_PASSED if result.exit_code == 0 else _CHECK_FAILED
            )

        return result

    # ------------------------------------------------------------------
    # Verification
    # ------------------------------------------------------------------
    def verify(
        self,
        *,
        error_text: str,
        test_files: List[str],
        patched_files: Dict[str, str],
        include_full_suite: bool = False,
        expected_fix_markers: Optional[List[str]] = None,
        plan_id: Optional[int] = None,
        proposal_id: Optional[str] = None,
        approval_user_id: Optional[int] = None,
        execution_status: Optional[str] = None,
        timeout: Optional[int] = None,
    ) -> RepairVerification:
        if not self.repository_root or not os.path.isdir(
            self.repository_root
        ):
            raise RepositoryError("A repository root is required.")

        repository = RepositoryService(self.repository_root)
        repository.index()

        analysis = RootCauseAnalyzer(self.repository_root).analyze(
            error_text
        )
        error_type = (analysis.error_type or "").split(".")[-1]

        verification = RepairVerification(
            affected_files=[
                item.get("path")
                for item in analysis.related_files
                if item.get("path")
            ],
            plan_id=plan_id,
            proposal_id=proposal_id,
            approval_user_id=approval_user_id,
            execution_status=execution_status,
        )

        test_files = list(test_files or [])
        if not test_files and not include_full_suite:
            verification.status = STATUS_NOT_RUN
            verification.reason = "No tests were selected for verification."
            return verification

        baseline_workspace = self.copy_workspace(repository)
        after_workspace = self.copy_workspace(repository)

        try:
            self.apply_files(after_workspace, patched_files)

            if test_files:
                verification.baseline_targeted = self.run_tests(
                    baseline_workspace, test_files, timeout=timeout
                )
                verification.targeted = self.run_tests(
                    after_workspace, test_files, timeout=timeout
                )

            if include_full_suite:
                verification.baseline_regression = self.run_tests(
                    baseline_workspace, [], timeout=timeout
                )
                verification.regression = self.run_tests(
                    after_workspace, [], timeout=timeout
                )

            combined_after = "\n".join(
                item.output_excerpt
                for item in (
                    verification.targeted, verification.regression
                )
                if item is not None
            )
            combined_before = "\n".join(
                item.output_excerpt
                for item in (
                    verification.baseline_targeted,
                    verification.baseline_regression,
                )
                if item is not None
            )

            if error_type:
                verification.original_error_in_baseline = (
                    error_type in combined_before
                )
                verification.original_error_after = (
                    error_type in combined_after
                )

            baseline_failed = set()
            for item in (
                verification.baseline_targeted,
                verification.baseline_regression,
            ):
                if item is not None:
                    baseline_failed.update(item.failed_tests)

            after_failed = set()
            for item in (verification.targeted, verification.regression):
                if item is not None:
                    after_failed.update(item.failed_tests)

            verification.new_failures = sorted(after_failed - baseline_failed)
            verification.preexisting_failures = sorted(
                after_failed & baseline_failed
            )
            verification.fixed_tests = sorted(
                baseline_failed - after_failed
            )
            verification.metadata = {
                "error_type": analysis.error_type,
                "baseline_failed": sorted(baseline_failed),
                "after_failed": sorted(after_failed),
                "include_full_suite": include_full_suite,
                "targeted_test_files": test_files,
            }

            if expected_fix_markers:
                merged = "\n".join(
                    (patched_files or {}).values()
                )
                verification.patch_verified = all(
                    marker in merged for marker in expected_fix_markers
                )

            verification.status = self._classify(verification)

        finally:
            shutil.rmtree(baseline_workspace, ignore_errors=True)
            shutil.rmtree(after_workspace, ignore_errors=True)

        return verification

    @staticmethod
    def _classify(verification: RepairVerification) -> str:
        targeted = verification.targeted
        regression = verification.regression

        if targeted is None and regression is None:
            verification.reason = "No tests were executed."
            return STATUS_NOT_RUN

        if (
            (targeted is not None and targeted.status == _CHECK_TIMED_OUT)
            or (regression is not None and regression.status == _CHECK_TIMED_OUT)
        ):
            verification.reason = "A verification run timed out."
            return STATUS_INCONCLUSIVE

        if verification.patch_verified is False:
            verification.reason = (
                "The intended fix is not present in the patched files."
            )
            return STATUS_INCONCLUSIVE

        if verification.new_failures:
            verification.reason = (
                "The repair introduced new failing tests."
            )
            return STATUS_FAILED

        if targeted is not None and targeted.status == _CHECK_FAILED:
            verification.reason = "The targeted tests still fail."
            return STATUS_FAILED

        if (
            verification.original_error_in_baseline
            and verification.original_error_after
        ):
            verification.reason = (
                "The original error still appears in the test output."
            )
            return STATUS_FAILED

        if regression is not None and regression.status == _CHECK_FAILED:
            verification.reason = (
                "The targeted tests pass but pre-existing failures remain."
            )
            return STATUS_PARTIAL

        if targeted is not None and targeted.status == _CHECK_PASSED:
            verification.reason = (
                "Targeted tests pass with no new failures."
            )
            return STATUS_PASSED

        verification.reason = "The result could not be judged."
        return STATUS_INCONCLUSIVE

    # ------------------------------------------------------------------
    # Repair history
    # ------------------------------------------------------------------
    @staticmethod
    def persist(
        verification: RepairVerification,
        *,
        plan_id: int,
        user_id: int,
    ) -> bool:
        try:
            from app.models import DebuggingPlanRecord
            from extensions import db

            record = DebuggingPlanRecord.query.filter_by(
                id=plan_id, user_id=user_id
            ).first()
            if record is None:
                return False

            plan = dict(record.plan or {})
            plan["verification"] = verification.to_dict()
            record.plan = plan
            db.session.commit()
            return True
        except Exception:
            logger.warning("Could not persist verification", exc_info=True)
            try:
                from extensions import db

                db.session.rollback()
            except Exception:
                pass
            return False

    @staticmethod
    def load(plan_id: int, user_id: int) -> Optional[Dict[str, Any]]:
        try:
            from app.models import DebuggingPlanRecord

            record = DebuggingPlanRecord.query.filter_by(
                id=plan_id, user_id=user_id
            ).first()
            if record is None:
                return None
            return dict((record.plan or {}).get("verification") or {})
        except Exception:
            return None
