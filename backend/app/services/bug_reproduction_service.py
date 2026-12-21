"""Bug reproduction engine (controlled, read-only).

Builds a reproduction scenario from the parsed error and root-cause analysis,
discovers related tests in the repository, runs them in a temporary copy of the
repository with a timeout and a sanitized environment, captures the failure,
and classifies it:

``reproduced``      the tests failed and the original error (or an equivalent
                    one) appears in the output,
``not_reproduced``  the tests passed (the bug did not occur),
``inconclusive``    tests failed for a different reason, or nothing ran,
``timed_out``       the run exceeded its time limit.

Only ``pytest`` is executed: no shell, no arbitrary commands, no external side
effects. The original repository is never modified.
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
MAX_TEST_FILES = 5
DEFAULT_TIMEOUT = 60
MAX_OUTPUT_CHARS = 8000
MAX_EVIDENCE_CHARS = 2000

STATUS_REPRODUCED = "reproduced"
STATUS_NOT_REPRODUCED = "not_reproduced"
STATUS_INCONCLUSIVE = "inconclusive"
STATUS_TIMED_OUT = "timed_out"


@dataclass
class ReproductionResult:
    status: str = STATUS_INCONCLUSIVE
    original_error_matched: bool = False
    execution: Dict[str, Any] = field(default_factory=dict)
    evidence: Dict[str, Any] = field(default_factory=dict)
    reason: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "status": self.status,
            "original_error_matched": self.original_error_matched,
            "execution": dict(self.execution),
            "evidence": dict(self.evidence),
            "reason": self.reason,
        }


class BugReproductionService:
    def __init__(
        self,
        repository_root: Optional[str] = None,
        *,
        timeout: int = DEFAULT_TIMEOUT,
        max_test_files: int = MAX_TEST_FILES,
    ):
        self.repository_root = repository_root
        self.timeout = max(1, int(timeout))
        self.max_test_files = max(1, int(max_test_files))

    # ------------------------------------------------------------------
    # Discovery
    # ------------------------------------------------------------------
    def _repository(self) -> RepositoryService:
        if not self.repository_root or not os.path.isdir(
            self.repository_root
        ):
            raise RepositoryError("A repository root is required.")
        service = RepositoryService(self.repository_root)
        service.index()
        return service

    @staticmethod
    def _stems(files: List[str]) -> List[str]:
        stems = []
        for path in files:
            stem = os.path.splitext(os.path.basename(path))[0].lower()
            if stem and stem not in ("__init__", "index") and stem not in stems:
                stems.append(stem)
        return stems

    def discover_tests(self, analysis) -> List[str]:
        """Find test files related to the affected files/functions."""
        repository = self._repository()

        related = [
            item.get("path")
            for item in (analysis.related_files or [])
            if item.get("path")
        ]
        hypothesis_files = [
            getattr(hypothesis, "file", None)
            for hypothesis in (analysis.root_causes or [])
            if getattr(hypothesis, "file", None)
        ]
        affected = list(dict.fromkeys(related + hypothesis_files))

        stems = self._stems(affected)
        symbols = [
            getattr(hypothesis, "symbol", None)
            for hypothesis in (analysis.root_causes or [])
            if getattr(hypothesis, "symbol", None)
        ]

        direct_test_files = [
            path
            for path in affected
            if os.path.basename(path).startswith("test_")
            and path.endswith(".py")
        ]

        candidates: List[str] = list(direct_test_files)
        content_matches: List[str] = []

        for path, item in repository.files.items():
            name = os.path.basename(path).lower()
            if not (name.startswith("test_") and path.endswith(".py")):
                continue
            if path in candidates:
                continue

            if any(stem in name for stem in stems):
                candidates.append(path)
                continue

            try:
                content = repository.read_file(path, max_chars=20000)
            except RepositoryError:
                continue

            lowered = content.lower()
            if any(stem in lowered for stem in stems) or any(
                symbol and symbol in content for symbol in symbols
            ):
                content_matches.append(path)

        # A filename match is strong evidence; content matches only fill the
        # remaining slots when nothing matched by name.
        if not candidates:
            candidates.extend(content_matches)

        return candidates[: self.max_test_files]

    # ------------------------------------------------------------------
    # Scenario
    # ------------------------------------------------------------------
    def build_scenario(
        self,
        error_text: str,
        *,
        analysis=None,
    ) -> Dict[str, Any]:
        if analysis is None:
            analysis = RootCauseAnalyzer(
                self.repository_root
            ).analyze(error_text)

        tests = self.discover_tests(analysis)

        return {
            "error_type": analysis.error_type,
            "category": analysis.category,
            "related_files": [
                item.get("path") for item in analysis.related_files
            ],
            "test_files": tests,
            "command": (
                [sys.executable, "-m", "pytest", "-q", *tests]
                if tests
                else []
            ),
        }

    # ------------------------------------------------------------------
    # Controlled execution
    # ------------------------------------------------------------------
    @staticmethod
    def _copy_workspace(repository: RepositoryService) -> str:
        workspace = tempfile.mkdtemp(prefix="cg_repro_ws_")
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

    def _correlate(self, analysis, output: str) -> List[str]:
        signals: List[str] = []
        lowered = output.lower()

        error_type = (analysis.error_type or "").split(".")[-1]
        if error_type and error_type.lower() in lowered:
            signals.append(f"error type '{error_type}' appears in the output")

        tokens = [
            token
            for token in re.findall(r"[A-Za-z_]\w{3,}", analysis.message or "")
            if token.lower() not in {"error", "cannot", "object", "none"}
        ]
        matched = [token for token in tokens if token in output]
        if matched:
            signals.append(
                "message identifiers appear: " + ", ".join(matched[:3])
            )

        for hypothesis in analysis.root_causes or []:
            symbol = hypothesis.symbol
            if symbol and symbol in output:
                signals.append(f"function '{symbol}' appears in the output")
                break

        return list(dict.fromkeys(signals))[:5]

    def reproduce(
        self,
        error_text: str,
        *,
        analysis=None,
        timeout: Optional[int] = None,
    ) -> ReproductionResult:
        try:
            repository = self._repository()
        except RepositoryError as error:
            return ReproductionResult(
                status=STATUS_INCONCLUSIVE, reason=str(error)
            )

        scenario = self.build_scenario(error_text, analysis=analysis)
        if analysis is None:
            analysis = RootCauseAnalyzer(
                self.repository_root
            ).analyze(error_text)

        test_files = scenario["test_files"]
        if not test_files:
            return ReproductionResult(
                status=STATUS_INCONCLUSIVE,
                execution={"exit_code": None, "timed_out": False},
                evidence={
                    "test_file": None,
                    "output_excerpt": "",
                    "matched_signals": [],
                },
                reason="No related tests were found in the repository.",
            )

        from app.services.code_execution_service import CodeExecutionService

        workspace = self._copy_workspace(repository)
        started = time.perf_counter()
        timed_out = False
        exit_code: Optional[int] = None
        output = ""

        try:
            try:
                completed = subprocess.run(
                    [sys.executable, "-m", "pytest", "-q", *test_files],
                    cwd=workspace,
                    env=CodeExecutionService.sanitized_env(),
                    capture_output=True,
                    text=True,
                    timeout=max(1, int(timeout or self.timeout)),
                    stdin=subprocess.DEVNULL,
                )
                exit_code = completed.returncode
                output = (
                    (completed.stdout or "") + (completed.stderr or "")
                )[:MAX_OUTPUT_CHARS]
            except subprocess.TimeoutExpired as error:
                timed_out = True
                output = (
                    str(error.stdout or "") + str(error.stderr or "")
                )[:MAX_OUTPUT_CHARS]
        finally:
            shutil.rmtree(workspace, ignore_errors=True)

        duration_ms = int((time.perf_counter() - started) * 1000)
        signals = self._correlate(analysis, output)
        matched = bool(signals)

        if timed_out:
            status = STATUS_TIMED_OUT
            reason = "The reproduction run timed out."
        elif exit_code == 0:
            status = STATUS_NOT_REPRODUCED
            reason = "The related tests passed, so the bug did not occur."
        elif matched:
            status = STATUS_REPRODUCED
            reason = "The tests failed with the original error."
        else:
            status = STATUS_INCONCLUSIVE
            reason = (
                "The tests failed for a different reason than the "
                "reported error."
            )

        return ReproductionResult(
            status=status,
            original_error_matched=matched,
            execution={
                "exit_code": exit_code,
                "timed_out": timed_out,
                "duration_ms": duration_ms,
                "test_files": test_files,
                "test_count": len(test_files),
            },
            evidence={
                "test_file": test_files[0],
                "output_excerpt": output[-MAX_EVIDENCE_CHARS:],
                "matched_signals": signals,
            },
            reason=reason,
        )
