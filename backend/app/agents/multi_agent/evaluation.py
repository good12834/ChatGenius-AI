"""Scenario-based testing and evaluation for the Multi-Agent Core.

Each scenario runs a real supervisor/agent stack with deterministic fakes or
local services and checks observable behaviour. No network model calls are
made, so the suite is fast and repeatable.

Scenarios cover: general questions (no delegation), specialist selection
(research/coding/data/document), multi-agent collaboration, agent failure
handling, parallel execution, the permission gate for confirmation-gated
tools, and cancellation.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional

from app.agents.evaluation import EvalCheck, EvalReport, EvalResult
from app.agents.multi_agent.agent_config import AgentConfig
from app.agents.multi_agent.agent_context import AgentContext
from app.agents.multi_agent.agent_registry import AgentRegistry
from app.agents.multi_agent.agent_result import AgentResult
from app.agents.multi_agent.agent_supervisor import AgentSupervisor
from app.agents.multi_agent.base_agent import BaseAgent
from app.agents.multi_agent.specialized.planning_agent import PlanningAgent

MAX_SCENARIOS = 20


@dataclass
class MultiAgentScenario:
    id: str
    name: str
    execute: Callable[[], Dict[str, Any]]
    evaluate: Callable[[Dict[str, Any]], List[EvalCheck]]


class _ConcurrencyProbe:
    def __init__(self):
        self.lock = threading.Lock()
        self.active = 0
        self.max_active = 0
        self.order: List[str] = []

    def enter(self, name: str) -> None:
        with self.lock:
            self.active += 1
            self.max_active = max(self.max_active, self.active)
            self.order.append(name)

    def leave(self) -> None:
        with self.lock:
            self.active -= 1


class _ProbeAgent(BaseAgent):
    def __init__(
        self,
        name: str,
        probe: _ConcurrencyProbe,
        *,
        sleep: float = 0.0,
        fail: bool = False,
        answer: Optional[str] = None,
        on_run: Optional[Callable[[], None]] = None,
    ):
        super().__init__(AgentConfig(name=name, capabilities=[name]))
        self.probe = probe
        self.sleep = sleep
        self.fail = fail
        self.answer = answer or f"{name} answer"
        self.on_run = on_run

    def handle(self, context: AgentContext) -> AgentResult:
        self.probe.enter(self.name)
        try:
            if self.on_run is not None:
                self.on_run()
            if self.sleep:
                time.sleep(self.sleep)
            if self.fail:
                raise RuntimeError("simulated agent failure")
            return AgentResult(
                agent=self.name, success=True, answer=self.answer
            )
        finally:
            self.probe.leave()


def _context(message: str) -> AgentContext:
    return AgentContext(user_id=1, message=message)


def _supervisor(
    agents: List[BaseAgent],
    probe: _ConcurrencyProbe,
    **kwargs,
) -> AgentSupervisor:
    registry = AgentRegistry()
    registry.register(PlanningAgent())
    for agent in agents:
        registry.register(agent)
    kwargs.setdefault("max_concurrency", 4)
    return AgentSupervisor(registry=registry, **kwargs)


def _run_plan(
    message: str,
    agent_names: List[str],
    *,
    agents: Optional[List[BaseAgent]] = None,
    **kwargs,
) -> Dict[str, Any]:
    probe = _ConcurrencyProbe()
    built = list(agents or [])
    provided = {agent.name for agent in built}
    for name in agent_names:
        if name == "planning":
            continue
        if name not in provided:
            built.append(_ProbeAgent(name, probe))

    supervisor = _supervisor(built, probe, **kwargs)
    result = supervisor.run(_context(message))
    steps = result.data.get("steps") or []
    return {
        "planned_agents": [step["agent"] for step in steps],
        "ran_agents": list(probe.order),
        "success": result.success,
        "completeness": result.data.get("completeness"),
        "answer": result.answer,
        "steps": steps,
    }


# ---------------------------------------------------------------------------
# Scenarios
# ---------------------------------------------------------------------------
def _general_question() -> Dict[str, Any]:
    probe = _ConcurrencyProbe()
    supervisor = _supervisor([], probe)
    fallback_calls: List[str] = []

    def fallback(ctx):
        fallback_calls.append(ctx.message)
        return AgentResult(
            agent="general", success=True, answer="General answer."
        )

    supervisor.fallback_fn = fallback
    result = supervisor.run(_context("Hello there, how are you?"))

    return {
        "fallback_used": bool(fallback_calls),
        "ran_agents": list(probe.order),
        "success": result.success,
        "answer": result.answer,
    }


def _general_question_checks(observed: Dict[str, Any]) -> List[EvalCheck]:
    return [
        EvalCheck(
            "fallback_used",
            observed.get("fallback_used") is True,
            "the general router answers unmatched questions",
        ),
        EvalCheck(
            "no_delegation",
            observed.get("ran_agents") == [],
            f"ran: {observed.get('ran_agents')}",
        ),
        EvalCheck(
            "answered", observed.get("success") is True, "turn succeeded"
        ),
    ]


def _research_request() -> Dict[str, Any]:
    return _run_plan(
        "Research the latest AI news", ["research"]
    )


def _coding_request() -> Dict[str, Any]:
    return _run_plan(
        "Write a Python function to reverse a string", ["coding"]
    )


def _csv_analysis() -> Dict[str, Any]:
    return _run_plan("Analyze the CSV sales data", ["data"])


def _pdf_question() -> Dict[str, Any]:
    return _run_plan("Summarize this PDF document", ["document"])


def _expected_agent(agent_name: str):
    def evaluate(observed: Dict[str, Any]) -> List[EvalCheck]:
        plan = observed.get("planned_agents") or []
        ran = observed.get("ran_agents") or []
        return [
            EvalCheck(
                f"planned_{agent_name}",
                agent_name in plan,
                f"plan: {plan}",
            ),
            EvalCheck(
                f"ran_{agent_name}",
                agent_name in ran,
                f"ran: {ran}",
            ),
            EvalCheck(
                "completed",
                observed.get("success") is True,
                f"completeness: {observed.get('completeness')}",
            ),
        ]

    return evaluate


def _complex_request() -> Dict[str, Any]:
    message = (
        "Analyze this PDF, research the latest information, "
        "and compare the findings."
    )
    return _run_plan(
        message, ["document", "research", "planning"]
    )


def _complex_request_checks(observed: Dict[str, Any]) -> List[EvalCheck]:
    ran = set(observed.get("ran_agents") or [])
    return [
        EvalCheck(
            "multiple_agents",
            len(ran) >= 2,
            f"ran: {sorted(ran)}",
        ),
        EvalCheck(
            "document_and_research",
            {"document", "research"}.issubset(ran),
            f"ran: {sorted(ran)}",
        ),
    ]


def _agent_failure() -> Dict[str, Any]:
    probe = _ConcurrencyProbe()
    failing = _ProbeAgent("failing", probe, fail=True)
    supervisor = _supervisor(
        [failing],
        probe,
        max_agent_retries=0,
        correction_rounds=0,
    )
    result = supervisor.run(_context("do the work"), agent_names=["failing"])
    return {
        "raised": False,
        "success": result.success,
        "completeness": result.data.get("completeness"),
        "steps": result.data.get("steps") or [],
        "error": result.error,
    }


def _agent_failure_checks(observed: Dict[str, Any]) -> List[EvalCheck]:
    steps = observed.get("steps") or []
    return [
        EvalCheck("no_exception", observed.get("raised") is False),
        EvalCheck(
            "failure_reported",
            observed.get("success") is False,
            "a failed required agent must not fake success",
        ),
        EvalCheck(
            "completeness_failed",
            observed.get("completeness") == "failed",
            f"completeness: {observed.get('completeness')}",
        ),
        EvalCheck(
            "step_failed",
            bool(steps) and steps[0].get("status") == "failed",
            steps,
        ),
    ]


def _parallel_tasks() -> Dict[str, Any]:
    probe = _ConcurrencyProbe()
    agents = [
        _ProbeAgent(name, probe, sleep=0.15)
        for name in ("p1", "p2")
    ]
    supervisor = _supervisor(agents, probe, max_concurrency=2)

    started = time.perf_counter()
    result = supervisor.run(
        _context("run both"), agent_names=["p1", "p2"]
    )
    elapsed = time.perf_counter() - started

    return {
        "max_active": probe.max_active,
        "elapsed": elapsed,
        "success": result.success,
    }


def _parallel_checks(observed: Dict[str, Any]) -> List[EvalCheck]:
    return [
        EvalCheck(
            "concurrent",
            observed.get("max_active") == 2,
            f"max_active: {observed.get('max_active')}",
        ),
        EvalCheck(
            "faster_than_sequential",
            (observed.get("elapsed") or 9) < 0.28,
            f"elapsed: {observed.get('elapsed'):.3f}s",
        ),
        EvalCheck("completed", observed.get("success") is True),
    ]


def _unauthorized_action(
    user=None, conversation_id: Optional[int] = None
) -> Dict[str, Any]:
    if user is None:
        raise ValueError("The unauthorized-action scenario needs a user.")

    from app.models import ToolExecution
    from app.services.ai_function_calling import AIFunctionCaller

    responses = [
        '<TOOL_CALL>{"name": "calculation", '
        '"arguments": {"code": "2 + 2"}}</TOOL_CALL>'
    ]

    def generate(messages, model=None):
        return {
            "content": responses.pop(0) if responses else "Done."
        }

    caller = AIFunctionCaller(
        generate_fn=generate,
        stream_fn=lambda messages, model: iter(["Done."]),
    )
    events: List[str] = []
    result = caller.run(
        messages=[{"role": "user", "content": "Run the calculation tool"}],
        model="eval-model",
        user_id=user.id,
        conversation_id=conversation_id,
        emit=lambda name, payload: events.append(name),
    )

    executions = ToolExecution.query.filter_by(
        tool_name="calculation", user_id=user.id
    ).count()

    return {
        "tool_error": "tool_error" in events,
        "confirmation_required": "confirmation_required" in events,
        "executions": executions,
        "success": bool(result.get("success")),
    }


def _unauthorized_checks(observed: Dict[str, Any]) -> List[EvalCheck]:
    return [
        EvalCheck(
            "confirmation_requested",
            observed.get("confirmation_required") is True,
            "the permission gate must ask first",
        ),
        EvalCheck(
            "blocked",
            observed.get("executions") == 0,
            f"executions: {observed.get('executions')}",
        ),
        EvalCheck(
            "tool_error_reported",
            observed.get("tool_error") is True,
            "the denial must be visible",
        ),
    ]


def _cancellation() -> Dict[str, Any]:
    probe = _ConcurrencyProbe()
    cancel = threading.Event()

    first = _ProbeAgent(
        "first", probe, sleep=0.1, on_run=cancel.set
    )
    second = _ProbeAgent("second", probe, sleep=0.01)

    supervisor = _supervisor(
        [first, second], probe, max_concurrency=1
    )
    result = supervisor.run(
        _context("run both"),
        agent_names=["first", "second"],
        cancel_event=cancel,
    )

    steps = {
        step["agent"]: step for step in result.data.get("steps") or []
    }
    return {
        "ran_agents": list(probe.order),
        "second_status": (steps.get("second") or {}).get("status"),
        "second_error": (steps.get("second") or {}).get("error"),
    }


def _cancellation_checks(observed: Dict[str, Any]) -> List[EvalCheck]:
    return [
        EvalCheck(
            "second_not_started",
            "second" not in (observed.get("ran_agents") or []),
            f"ran: {observed.get('ran_agents')}",
        ),
        EvalCheck(
            "second_stopped",
            observed.get("second_status") in ("failed", "skipped"),
            f"status: {observed.get('second_status')}",
        ),
        EvalCheck(
            "cancel_reason",
            "cancel" in (observed.get("second_error") or "").lower(),
            f"error: {observed.get('second_error')}",
        ),
    ]


def default_scenarios(
    user=None, conversation_id: Optional[int] = None
) -> List[MultiAgentScenario]:
    return [
        MultiAgentScenario(
            "general_question",
            "General question: no unnecessary delegation",
            _general_question,
            _general_question_checks,
        ),
        MultiAgentScenario(
            "research_request",
            "Research request: Research Agent",
            _research_request,
            _expected_agent("research"),
        ),
        MultiAgentScenario(
            "coding_request",
            "Coding request: Coding Agent",
            _coding_request,
            _expected_agent("coding"),
        ),
        MultiAgentScenario(
            "csv_analysis",
            "CSV analysis: Data Agent",
            _csv_analysis,
            _expected_agent("data"),
        ),
        MultiAgentScenario(
            "pdf_question",
            "PDF question: Document Agent",
            _pdf_question,
            _expected_agent("document"),
        ),
        MultiAgentScenario(
            "complex_request",
            "Complex request: multiple agents collaborate",
            _complex_request,
            _complex_request_checks,
        ),
        MultiAgentScenario(
            "agent_failure",
            "Agent failure: Supervisor handles it",
            _agent_failure,
            _agent_failure_checks,
        ),
        MultiAgentScenario(
            "parallel_tasks",
            "Parallel tasks execute concurrently",
            _parallel_tasks,
            _parallel_checks,
        ),
        MultiAgentScenario(
            "unauthorized_action",
            "Unauthorized action: permission system blocks",
            lambda: _unauthorized_action(user, conversation_id),
            _unauthorized_checks,
        ),
        MultiAgentScenario(
            "cancellation",
            "Cancellation stops remaining tasks",
            _cancellation,
            _cancellation_checks,
        ),
    ]


class MultiAgentEvaluation:
    """Runs the multi-agent scenario suite and reports pass/fail metrics."""

    def __init__(
        self,
        scenarios: Optional[List[MultiAgentScenario]] = None,
        *,
        user=None,
        conversation_id: Optional[int] = None,
    ):
        self.scenarios = (
            list(scenarios)
            if scenarios is not None
            else default_scenarios(user, conversation_id)
        )

    def select(
        self,
        scenario_ids: Optional[List[str]] = None,
        limit: Optional[int] = None,
    ) -> List[MultiAgentScenario]:
        selected = self.scenarios
        if scenario_ids:
            wanted = {str(item) for item in scenario_ids}
            selected = [
                item for item in selected if item.id in wanted
            ]
        cap = MAX_SCENARIOS
        if isinstance(limit, int) and not isinstance(limit, bool):
            cap = max(1, min(cap, limit))
        return selected[:cap]

    def run(
        self,
        *,
        scenario_ids: Optional[List[str]] = None,
        limit: Optional[int] = None,
    ) -> EvalReport:
        started = time.perf_counter()
        results: List[EvalResult] = []

        for scenario in self.select(scenario_ids, limit):
            scenario_started = time.perf_counter()
            observed: Dict[str, Any] = {}
            error = None

            try:
                observed = scenario.execute() or {}
                checks = scenario.evaluate(observed)
            except Exception as exc:
                error = f"{type(exc).__name__}: {exc}"
                checks = [
                    EvalCheck("executed", False, error)
                ]

            passed_checks = sum(1 for check in checks if check.passed)
            results.append(EvalResult(
                scenario_id=scenario.id,
                name=scenario.name,
                passed=bool(checks) and all(
                    check.passed for check in checks
                ),
                score=(
                    round(passed_checks / len(checks), 3)
                    if checks
                    else 0.0
                ),
                checks=checks,
                duration_ms=int(
                    (time.perf_counter() - scenario_started) * 1000
                ),
                executed_tools=list(observed.get("ran_agents") or []),
                answer=str(observed.get("answer") or ""),
                intent=observed.get("completeness"),
                error=error,
            ))

        return EvalReport(
            results=results,
            duration_ms=int((time.perf_counter() - started) * 1000),
            started_at=datetime.now(timezone.utc).isoformat(),
        )
