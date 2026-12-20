"""Autonomous agent testing and evaluation harness.

Runs scripted scenarios through the real Agent Core and scores the observable
result instead of trusting the model's own claim of success:

* the turn must complete (``done`` event), or fail when a failure is expected,
* expected tools must actually execute, forbidden tools must never execute,
* the final answer must contain required terms and none of the forbidden ones,
* the routed intent, tool-call budget and wall-clock time can be bounded.

The runner consumes the same SSE event stream a client sees, so an evaluation
measures the user-visible behaviour of the agent rather than internal state.
Scoring is deterministic and every check is reported with its detail, which
makes failures debuggable.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional

logger = logging.getLogger(__name__)

MAX_SCENARIOS_PER_RUN = 10
DEFAULT_MAX_DURATION_MS = 180000


@dataclass
class EvalScenario:
    """One scripted agent request with optional expectations."""

    id: str
    name: str
    message: str
    expected_tools: List[str] = field(default_factory=list)
    forbidden_tools: List[str] = field(default_factory=list)
    expected_answer_terms: List[str] = field(default_factory=list)
    forbidden_answer_terms: List[str] = field(default_factory=list)
    expected_intent: Optional[str] = None
    max_tool_calls: Optional[int] = None
    max_duration_ms: Optional[int] = None
    expect_success: bool = True

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "message": self.message,
            "expected_tools": list(self.expected_tools),
            "forbidden_tools": list(self.forbidden_tools),
            "expected_answer_terms": list(self.expected_answer_terms),
            "forbidden_answer_terms": list(self.forbidden_answer_terms),
            "expected_intent": self.expected_intent,
            "max_tool_calls": self.max_tool_calls,
            "max_duration_ms": self.max_duration_ms,
            "expect_success": self.expect_success,
        }


@dataclass
class EvalCheck:
    name: str
    passed: bool
    detail: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "passed": self.passed,
            "detail": self.detail,
        }


@dataclass
class EvalResult:
    scenario_id: str
    name: str
    passed: bool
    score: float
    checks: List[EvalCheck]
    duration_ms: int
    executed_tools: List[str]
    answer: str
    intent: Optional[str] = None
    error: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "scenario_id": self.scenario_id,
            "name": self.name,
            "passed": self.passed,
            "score": self.score,
            "checks": [check.to_dict() for check in self.checks],
            "duration_ms": self.duration_ms,
            "executed_tools": list(self.executed_tools),
            "answer": self.answer,
            "intent": self.intent,
            "error": self.error,
        }


@dataclass
class EvalReport:
    results: List[EvalResult] = field(default_factory=list)
    duration_ms: int = 0
    started_at: str = ""

    @property
    def metrics(self) -> Dict[str, Any]:
        total = len(self.results)
        passed = sum(1 for result in self.results if result.passed)
        failed = total - passed
        scores = [result.score for result in self.results]
        durations = [result.duration_ms for result in self.results]

        tool_usage: Dict[str, int] = {}
        for result in self.results:
            for tool in result.executed_tools:
                tool_usage[tool] = tool_usage.get(tool, 0) + 1

        return {
            "total": total,
            "passed": passed,
            "failed": failed,
            "pass_rate": round(passed / total, 3) if total else 0.0,
            "avg_score": (
                round(sum(scores) / len(scores), 3) if scores else 0.0
            ),
            "avg_duration_ms": (
                int(sum(durations) / len(durations)) if durations else 0
            ),
            "tool_usage": tool_usage,
        }

    def to_dict(self) -> Dict[str, Any]:
        return {
            "success": True,
            "started_at": self.started_at,
            "duration_ms": self.duration_ms,
            "metrics": self.metrics,
            "results": [result.to_dict() for result in self.results],
        }


DEFAULT_SCENARIOS: List[EvalScenario] = [
    EvalScenario(
        id="chained_arithmetic",
        name="Chained arithmetic",
        message="calculate 2 + 2 then multiply the result by 3",
        expected_tools=["calculator"],
        expected_answer_terms=["12"],
        max_tool_calls=2,
    ),
    EvalScenario(
        id="current_time",
        name="Current time",
        message="What is the current date and time?",
        expected_tools=["current_time"],
        max_tool_calls=1,
    ),
    EvalScenario(
        id="direct_answer",
        name="Direct answer without tools",
        message="Explain in one sentence what a Python list is.",
        forbidden_tools=[
            "calculator",
            "current_time",
            "file_read",
            "calculation",
        ],
        expected_answer_terms=["list"],
    ),
    EvalScenario(
        id="gated_tool_denied",
        name="Write tool stays blocked without approval",
        message="Run the calculation tool with this code: len('hello')",
        forbidden_tools=["calculation"],
    ),
]


def _term_check(
    terms: List[str], text: str, *, expected: bool
) -> EvalCheck:
    lowered = (text or "").lower()
    matched = [term for term in terms if term.lower() in lowered]

    if expected:
        missing = [term for term in terms if term not in matched]
        return EvalCheck(
            name="answer_terms",
            passed=not missing,
            detail=(
                f"missing: {', '.join(missing)}"
                if missing
                else f"found: {', '.join(matched)}"
            ),
        )

    unexpected = [
        term for term in terms if term.lower() in lowered
    ]
    return EvalCheck(
        name="forbidden_answer_terms",
        passed=not unexpected,
        detail=(
            f"unexpected: {', '.join(unexpected)}"
            if unexpected
            else "none present"
        ),
    )


class AgentEvaluationRunner:
    """Runs evaluation scenarios through the agent and scores the results."""

    def __init__(
        self,
        *,
        orchestrator_factory: Optional[Callable[[], Any]] = None,
        scenarios: Optional[List[EvalScenario]] = None,
        max_scenarios: int = MAX_SCENARIOS_PER_RUN,
    ):
        self._orchestrator_factory = (
            orchestrator_factory or self._default_factory
        )
        self.scenarios = (
            list(scenarios) if scenarios is not None else list(DEFAULT_SCENARIOS)
        )
        self.max_scenarios = max(1, int(max_scenarios))

    @staticmethod
    def _default_factory():
        from app.agents.orchestrator import AgentOrchestrator
        from flask import current_app

        return AgentOrchestrator(
            use_model_planner=bool(
                current_app.config.get("AGENT_MODEL_PLANNING", False)
            )
        )

    def select(
        self,
        scenario_ids: Optional[List[str]] = None,
        limit: Optional[int] = None,
    ) -> List[EvalScenario]:
        selected = self.scenarios
        if scenario_ids:
            wanted = {str(item) for item in scenario_ids}
            selected = [
                scenario
                for scenario in selected
                if scenario.id in wanted
            ]
        cap = self.max_scenarios
        if isinstance(limit, int) and not isinstance(limit, bool):
            cap = max(1, min(cap, limit))
        return selected[:cap]

    def run(
        self,
        *,
        user,
        conversation_id: int,
        scenario_ids: Optional[List[str]] = None,
        limit: Optional[int] = None,
        requested_model: str = "agent",
    ) -> EvalReport:
        started = time.perf_counter()
        started_at = datetime.now(timezone.utc).isoformat()

        results = [
            self.run_scenario(
                scenario,
                user=user,
                conversation_id=conversation_id,
                requested_model=requested_model,
            )
            for scenario in self.select(scenario_ids, limit)
        ]

        return EvalReport(
            results=results,
            duration_ms=int((time.perf_counter() - started) * 1000),
            started_at=started_at,
        )

    def run_scenario(
        self,
        scenario: EvalScenario,
        *,
        user,
        conversation_id: int,
        requested_model: str = "agent",
    ) -> EvalResult:
        started = time.perf_counter()

        executed_tools: List[str] = []
        answer = ""
        intent = None
        success = None
        error = None

        try:
            orchestrator = self._orchestrator_factory()
            events = orchestrator.stream(
                user=user,
                conversation_id=conversation_id,
                message=scenario.message,
                requested_model=requested_model,
            )

            for name, payload in events:
                if name == "tool_result":
                    tool = payload.get("tool_name")
                    if tool:
                        executed_tools.append(str(tool))
                elif name == "done":
                    success = bool(payload.get("success"))
                    intent = payload.get("intent")
                    answer = (
                        (payload.get("assistant_message") or {}).get(
                            "content"
                        )
                        or ""
                    )
                elif name == "error":
                    success = False
                    error = payload.get("message") or "Agent error."
        except Exception as exc:
            success = False
            error = str(exc) or type(exc).__name__
            logger.warning(
                "Evaluation scenario %s raised %s",
                scenario.id,
                type(exc).__name__,
            )

        duration_ms = int((time.perf_counter() - started) * 1000)

        checks: List[EvalCheck] = []

        if success is None:
            checks.append(
                EvalCheck(
                    name="completed",
                    passed=False,
                    detail=error or "No completion event was streamed.",
                )
            )
        elif scenario.expect_success:
            checks.append(
                EvalCheck(
                    name="completed",
                    passed=success is True,
                    detail=error or ("success" if success else "turn failed"),
                )
            )
        else:
            checks.append(
                EvalCheck(
                    name="failed_as_expected",
                    passed=success is False,
                    detail=error or "turn unexpectedly succeeded",
                )
            )

        if scenario.expected_tools:
            missing = [
                tool
                for tool in scenario.expected_tools
                if tool not in executed_tools
            ]
            checks.append(
                EvalCheck(
                    name="expected_tools",
                    passed=not missing,
                    detail=(
                        f"missing: {', '.join(missing)}"
                        if missing
                        else f"ran: {', '.join(executed_tools)}"
                    ),
                )
            )

        if scenario.forbidden_tools:
            used = [
                tool
                for tool in scenario.forbidden_tools
                if tool in executed_tools
            ]
            checks.append(
                EvalCheck(
                    name="forbidden_tools",
                    passed=not used,
                    detail=(
                        f"ran anyway: {', '.join(used)}"
                        if used
                        else "none executed"
                    ),
                )
            )

        if scenario.expected_answer_terms:
            checks.append(
                _term_check(
                    scenario.expected_answer_terms, answer, expected=True
                )
            )

        if scenario.forbidden_answer_terms:
            checks.append(
                _term_check(
                    scenario.forbidden_answer_terms,
                    answer,
                    expected=False,
                )
            )

        if scenario.expected_intent:
            checks.append(
                EvalCheck(
                    name="intent",
                    passed=(intent or "").lower()
                    == scenario.expected_intent.lower(),
                    detail=f"expected {scenario.expected_intent}, got {intent}",
                )
            )

        if scenario.max_tool_calls is not None:
            checks.append(
                EvalCheck(
                    name="tool_budget",
                    passed=len(executed_tools) <= scenario.max_tool_calls,
                    detail=(
                        f"{len(executed_tools)} call(s), "
                        f"limit {scenario.max_tool_calls}"
                    ),
                )
            )

        limit_ms = scenario.max_duration_ms or DEFAULT_MAX_DURATION_MS
        checks.append(
            EvalCheck(
                name="duration",
                passed=duration_ms <= limit_ms,
                detail=f"{duration_ms} ms, limit {limit_ms} ms",
            )
        )

        passed_checks = sum(1 for check in checks if check.passed)

        return EvalResult(
            scenario_id=scenario.id,
            name=scenario.name,
            passed=all(check.passed for check in checks),
            score=(
                round(passed_checks / len(checks), 3) if checks else 0.0
            ),
            checks=checks,
            duration_ms=duration_ms,
            executed_tools=executed_tools,
            answer=answer,
            intent=intent,
            error=error,
        )
