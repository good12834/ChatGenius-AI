"""Analysis of one failed test run, fed back into the next repair attempt.

Distinguishes the original failures from newly introduced ones and produces a
short, actionable hint for the repair prompt.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional

MAX_EXCERPT_CHARS = 1500

_FAILED = re.compile(r"^(?:FAILED|ERROR)\s+(\S+)", re.MULTILINE)

STATUS_PASSED = "passed"
STATUS_FAILED = "failed"
STATUS_TIMED_OUT = "timed_out"
STATUS_ERROR = "error"
STATUS_NO_TESTS = "no_tests"


@dataclass
class RepairFeedback:
    status: str = STATUS_FAILED
    failing_tests: List[str] = field(default_factory=list)
    new_failures: List[str] = field(default_factory=list)
    original_failures: List[str] = field(default_factory=list)
    resolved_tests: List[str] = field(default_factory=list)
    timed_out: bool = False
    exit_code: Optional[int] = None
    summary: str = ""
    prompt_hint: str = ""
    output_excerpt: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "status": self.status,
            "failing_tests": list(self.failing_tests),
            "new_failures": list(self.new_failures),
            "original_failures": list(self.original_failures),
            "resolved_tests": list(self.resolved_tests),
            "timed_out": self.timed_out,
            "exit_code": self.exit_code,
            "summary": self.summary,
            "prompt_hint": self.prompt_hint,
            "output_excerpt": self.output_excerpt,
        }


class RepairFeedbackService:
    @staticmethod
    def _failed_tests(check: Dict[str, Any], output: str) -> List[str]:
        explicit = check.get("failed_tests")
        if isinstance(explicit, list) and explicit:
            return list(dict.fromkeys(str(item) for item in explicit))
        return list(dict.fromkeys(_FAILED.findall(output)))

    @classmethod
    def analyze(
        cls,
        check: Dict[str, Any],
        *,
        baseline_failures: Optional[Iterable[str]] = None,
    ) -> RepairFeedback:
        check = check if isinstance(check, dict) else {}
        output = str(
            check.get("output_excerpt") or check.get("output") or ""
        )

        failed = cls._failed_tests(check, output)
        baseline = set(
            str(item) for item in (baseline_failures or [])
            if str(item) and not str(item).startswith("<")
        )
        timed_out = bool(check.get("timed_out"))
        exit_code = check.get("exit_code")
        status_raw = str(check.get("status") or "")

        if timed_out or status_raw == "timed_out":
            status = STATUS_TIMED_OUT
        elif status_raw == "passed" or exit_code == 0:
            status = STATUS_PASSED
        elif exit_code is None and not output.strip():
            status = STATUS_ERROR
        elif not output.strip() and not failed:
            status = STATUS_NO_TESTS
        elif exit_code is None:
            status = STATUS_ERROR
        else:
            status = STATUS_FAILED

        new_failures = [item for item in failed if item not in baseline]
        original = [item for item in failed if item in baseline]
        resolved = sorted(baseline - set(failed))

        feedback = RepairFeedback(
            status=status,
            failing_tests=failed,
            new_failures=new_failures,
            original_failures=original,
            resolved_tests=resolved,
            timed_out=timed_out,
            exit_code=exit_code if isinstance(exit_code, int) else None,
            output_excerpt=output[-MAX_EXCERPT_CHARS:],
        )

        if status == STATUS_PASSED:
            feedback.summary = "All targeted tests pass."
            feedback.prompt_hint = (
                "The tests now pass. Keep the change minimal and do not "
                "refactor unrelated code."
            )
        elif status == STATUS_TIMED_OUT:
            feedback.summary = "The test run timed out."
            feedback.prompt_hint = (
                "The tests timed out. Simplify the change and avoid slow or "
                "blocking code."
            )
        elif new_failures:
            feedback.summary = (
                f"{len(new_failures)} new test failure(s) introduced."
            )
            feedback.prompt_hint = (
                "Your change introduced new failures: "
                + ", ".join(new_failures[:5])
                + ". Revert the risky part and fix the original bug only."
            )
        elif status == STATUS_FAILED:
            feedback.summary = f"{len(failed)} test(s) still failing."
            feedback.prompt_hint = (
                "These tests still fail: "
                + ", ".join(failed[:5])
                + ". Read their assertion output and fix the root cause."
            )
        else:
            feedback.summary = "The test result could not be interpreted."
            feedback.prompt_hint = (
                "Run the tests again or narrow them to a single file."
            )

        return feedback
