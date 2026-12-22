import os
import sys
import threading
import time
import unittest

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from config import Config  # noqa: E402

Config.SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
Config.JWT_SECRET_KEY = "test-jwt-secret-key-for-unit-tests"
Config.SECRET_KEY = "test-secret-key"

from app.agents.multi_agent.agent_aggregation import (  # noqa: E402
    ResultAggregator,
)
from app.agents.multi_agent.agent_config import AgentConfig  # noqa: E402
from app.agents.multi_agent.agent_context import AgentContext  # noqa: E402
from app.agents.multi_agent.agent_registry import AgentRegistry  # noqa: E402
from app.agents.multi_agent.agent_result import AgentResult  # noqa: E402
from app.agents.multi_agent.agent_supervisor import (  # noqa: E402
    AgentSupervisor,
)
from app.agents.multi_agent.base_agent import BaseAgent  # noqa: E402


class Tracker:
    def __init__(self):
        self.lock = threading.Lock()
        self.active = 0
        self.max_active = 0
        self.order = []
        self.starts = {}
        self.ends = {}

    def enter(self, name):
        with self.lock:
            self.active += 1
            self.max_active = max(self.max_active, self.active)
            self.order.append(name)
            self.starts[name] = time.perf_counter()

    def leave(self, name):
        with self.lock:
            self.active -= 1
            self.ends[name] = time.perf_counter()


class TimedAgent(BaseAgent):
    def __init__(
        self,
        name,
        tracker,
        *,
        sleep=0.1,
        answer=None,
        fail_times=0,
        on_run=None,
    ):
        super().__init__(
            AgentConfig(name=name, capabilities=[name])
        )
        self.tracker = tracker
        self.sleep = sleep
        self.answer = answer or f"{name} answer"
        self.fail_times = fail_times
        self.on_run = on_run
        self.calls = 0
        self.metadatas = []

    def handle(self, context):
        self.calls += 1
        self.metadatas.append(dict(context.metadata))
        self.tracker.enter(self.name)
        try:
            if self.on_run:
                self.on_run()
            time.sleep(self.sleep)
            if self.fail_times > 0:
                self.fail_times -= 1
                raise RuntimeError("temporary failure")
            return AgentResult(
                agent=self.name, success=True, answer=self.answer
            )
        finally:
            self.tracker.leave(self.name)


class StaticPlanner(BaseAgent):
    def __init__(self, steps):
        super().__init__(
            AgentConfig(name="planning", role="planner", capabilities=["plan"])
        )
        self.steps = steps

    def handle(self, context):
        return AgentResult(
            agent=self.name,
            success=True,
            answer="plan",
            data={"agent_steps": list(self.steps)},
        )


def context(message="do the work"):
    return AgentContext(user_id=1, message=message)


def build(agents, *, planner_steps=None, **supervisor_kwargs):
    registry = AgentRegistry()
    if planner_steps is not None:
        registry.register(StaticPlanner(planner_steps))
    for agent in agents:
        registry.register(agent)
    return AgentSupervisor(registry=registry, **supervisor_kwargs)


class ParallelExecutionTests(unittest.TestCase):
    def test_independent_agents_run_in_parallel(self):
        tracker = Tracker()
        agents = [
            TimedAgent(name, tracker, sleep=0.2)
            for name in ("alpha", "beta", "gamma")
        ]
        supervisor = build(agents, max_concurrency=3)

        started = time.perf_counter()
        result = supervisor.run(
            context(), agent_names=["alpha", "beta", "gamma"]
        )
        elapsed = time.perf_counter() - started

        self.assertTrue(result.success)
        self.assertEqual(tracker.max_active, 3)
        self.assertLess(elapsed, 0.55)
        self.assertEqual(result.data["completeness"], "complete")

    def test_max_concurrency_is_enforced(self):
        tracker = Tracker()
        agents = [
            TimedAgent(name, tracker, sleep=0.15)
            for name in ("a", "b", "c", "d")
        ]
        supervisor = build(agents, max_concurrency=2)

        supervisor.run(context(), agent_names=["a", "b", "c", "d"])

        self.assertEqual(tracker.max_active, 2)

    def test_dependency_management(self):
        tracker = Tracker()
        first = TimedAgent("first", tracker, sleep=0.15)
        second = TimedAgent("second", tracker, sleep=0.05)

        supervisor = build(
            [first, second],
            planner_steps=[
                {"agent": "first", "task": "Step one."},
                {
                    "agent": "second",
                    "task": "Step two.",
                    "depends_on": ["step_1"],
                },
            ],
        )
        result = supervisor.run(context())

        self.assertTrue(result.success)
        self.assertEqual(tracker.order, ["first", "second"])
        self.assertGreaterEqual(
            tracker.starts["second"], tracker.ends["first"]
        )
        steps = {step["agent"]: step for step in result.data["steps"]}
        self.assertEqual(steps["second"]["depends_on"], ["step_1"])

    def test_failed_dependency_skips_dependent(self):
        tracker = Tracker()
        failing = TimedAgent("failing", tracker, fail_times=99)
        dependent = TimedAgent("dependent", tracker)

        supervisor = build(
            [failing, dependent],
            planner_steps=[
                {"agent": "failing"},
                {"agent": "dependent", "depends_on": ["step_1"]},
            ],
            max_agent_retries=0,
        )
        result = supervisor.run(context())

        self.assertEqual(dependent.calls, 0)
        steps = {step["agent"]: step for step in result.data["steps"]}
        self.assertEqual(steps["dependent"]["status"], "skipped")
        self.assertEqual(result.data["completeness"], "failed")

    def test_per_agent_timeout(self):
        tracker = Tracker()
        slow = TimedAgent("slow", tracker, sleep=0.6)

        supervisor = build(
            [slow], max_concurrency=1, agent_timeout_seconds=0.1
        )
        result = supervisor.run(context(), agent_names=["slow"])

        steps = result.data["steps"]
        self.assertEqual(steps[0]["status"], "failed")
        self.assertIn("timed out", steps[0]["error"].lower())
        self.assertFalse(result.success)

    def test_retry_limits(self):
        tracker = Tracker()
        flaky = TimedAgent("flaky", tracker, fail_times=1)

        result = build(
            [flaky], max_agent_retries=1, max_concurrency=1
        ).run(context(), agent_names=["flaky"])

        self.assertEqual(flaky.calls, 2)
        self.assertEqual(result.data["steps"][0]["status"], "completed")

        tracker = Tracker()
        always = TimedAgent("always", tracker, fail_times=99)
        result = build(
            [always],
            max_agent_retries=1,
            max_concurrency=1,
            correction_rounds=0,
        ).run(context(), agent_names=["always"])

        self.assertEqual(always.calls, 2)
        self.assertEqual(result.data["steps"][0]["status"], "failed")

    def test_cancellation(self):
        tracker = Tracker()
        cancel_event = threading.Event()

        def trigger():
            time.sleep(0.05)
            cancel_event.set()

        first = TimedAgent(
            "first", tracker, sleep=0.15, on_run=trigger
        )
        second = TimedAgent("second", tracker, sleep=0.05)

        supervisor = build(
            [first, second], max_concurrency=1
        )
        result = supervisor.run(
            context(),
            agent_names=["first", "second"],
            cancel_event=cancel_event,
        )

        self.assertNotIn("second", tracker.order)
        steps = {step["agent"]: step for step in result.data["steps"]}
        self.assertIn(
            steps["second"]["status"], ("failed", "skipped")
        )
        self.assertIn(
            "cancel", (steps["second"]["error"] or "").lower()
        )

    def test_cancelled_agent_does_not_start(self):
        tracker = Tracker()
        agent = TimedAgent("alpha", tracker, sleep=0.01)
        cancel = threading.Event()
        cancel.set()

        ctx = context()
        ctx.metadata["cancel_event"] = cancel

        result = agent.run(ctx)

        self.assertFalse(result.success)
        self.assertIn("cancel", result.error.lower())
        self.assertEqual(tracker.order, [])
        self.assertEqual(agent.metadatas, [])

    def test_cancel_event_is_propagated_to_agents(self):
        tracker = Tracker()
        agent = TimedAgent("alpha", tracker, sleep=0.01)
        cancel = threading.Event()

        build([agent], max_concurrency=1).run(
            context(), agent_names=["alpha"], cancel_event=cancel
        )

        self.assertTrue(agent.metadatas)
        self.assertIs(agent.metadatas[0]["cancel_event"], cancel)

    def test_cancel_waits_for_running_worker(self):
        tracker = Tracker()
        cancel = threading.Event()
        first = TimedAgent(
            "first", tracker, sleep=0.2, on_run=cancel.set
        )
        second = TimedAgent("second", tracker, sleep=0.01)

        started = time.perf_counter()
        build([first, second], max_concurrency=1).run(
            context(),
            agent_names=["first", "second"],
            cancel_event=cancel,
        )
        elapsed = time.perf_counter() - started

        # The turn must not return while the worker is still operating.
        self.assertGreaterEqual(elapsed, 0.19)
        self.assertIn("first", tracker.ends)
        self.assertNotIn("second", tracker.order)

    def test_shared_time_budget(self):
        tracker = Tracker()
        first = TimedAgent("first", tracker, sleep=0.2)
        second = TimedAgent("second", tracker, sleep=0.05)

        supervisor = build(
            [first, second],
            max_concurrency=1,
            time_budget_ms=50,
        )
        result = supervisor.run(
            context(), agent_names=["first", "second"]
        )

        steps = {step["agent"]: step for step in result.data["steps"]}
        self.assertEqual(steps["first"]["status"], "completed")
        self.assertEqual(steps["second"]["status"], "skipped")
        self.assertIn("budget", steps["second"]["error"].lower())


    def test_retry_backoff_is_sliced_and_bounded(self):
        from unittest.mock import patch

        slept = []

        async def fake_sleep(seconds):
            slept.append(seconds)

        tracker = Tracker()
        agent = TimedAgent("always", tracker, fail_times=99)

        with patch(
            "app.agents.multi_agent.agent_supervisor.asyncio.sleep",
            new=fake_sleep,
        ):
            build(
                [agent],
                max_agent_retries=2,
                max_concurrency=1,
                correction_rounds=0,
            ).run(context(), agent_names=["always"])

        self.assertEqual(agent.calls, 3)
        # 0.25 s after the first failure, 0.5 s after the second.
        self.assertAlmostEqual(sum(slept), 0.75, places=2)
        self.assertGreater(len(slept), 2)  # sliced for cancellation

    def test_cancellation_during_backoff_stops_retries(self):
        from unittest.mock import patch

        cancel = threading.Event()

        async def fake_sleep(seconds):
            cancel.set()

        tracker = Tracker()
        agent = TimedAgent("flaky", tracker, fail_times=99)

        with patch(
            "app.agents.multi_agent.agent_supervisor.asyncio.sleep",
            new=fake_sleep,
        ):
            build(
                [agent],
                max_agent_retries=2,
                max_concurrency=1,
                correction_rounds=0,
            ).run(
                context(), agent_names=["flaky"], cancel_event=cancel
            )

        self.assertEqual(agent.calls, 1)

    def test_circuit_breaker_skips_repeated_failures(self):
        tracker = Tracker()
        agent = TimedAgent("broken", tracker, fail_times=99)

        result = build(
            [agent],
            planner_steps=[
                {"agent": "broken"},
                {
                    "agent": "broken",
                    "depends_on": ["step_1"],
                    "allow_failed_dependencies": True,
                },
            ],
            max_agent_retries=0,
            max_concurrency=1,
            correction_rounds=0,
        ).run(context())

        self.assertEqual(agent.calls, 1)
        steps = result.data["steps"]
        self.assertEqual(len(steps), 2)
        self.assertEqual(steps[1]["status"], "failed")
        self.assertIn("unavailable", (steps[1]["error"] or "").lower())

    def test_circuit_breaker_is_per_run(self):
        tracker = Tracker()
        agent = TimedAgent("broken", tracker, fail_times=99)
        supervisor = build(
            [agent],
            max_agent_retries=0,
            max_concurrency=1,
            correction_rounds=0,
        )

        supervisor.run(context(), agent_names=["broken"])
        supervisor.run(context(), agent_names=["broken"])

        self.assertEqual(agent.calls, 2)

    def test_recovered_agent_stays_available(self):
        tracker = Tracker()
        agent = TimedAgent("flaky", tracker, fail_times=1)

        build(
            [agent],
            max_agent_retries=1,
            max_concurrency=1,
            correction_rounds=0,
        ).run(context(), agent_names=["flaky", "flaky"])

        # failure + recovered attempt + second step
        self.assertEqual(agent.calls, 3)


class AggregationTests(unittest.TestCase):
    def test_dedupes_identifies_conflicts_and_checks_sources(self):
        alpha = AgentResult(
            agent="alpha",
            answer=(
                "Solar output is 10 MW [1]. "
                "The efficiency is high."
            ),
            data={"sources": [{"url": "https://a.example/report"}]},
            tools_used=["research"],
        )
        beta = AgentResult(
            agent="beta",
            answer=(
                "Solar output is 10 MW [1]. "
                "The efficiency is not high."
            ),
            data={
                "sources": [
                    {"url": "https://b.example/data"},
                    {"url": "https://b.example/data"},
                ]
            },
            tools_used=["data"],
        )

        report = ResultAggregator().aggregate([alpha, beta])

        self.assertGreaterEqual(report.duplicates_removed, 1)
        self.assertEqual(len(report.conflicts), 1)
        self.assertEqual(
            report.conflicts[0]["signal"], "negation_contrast"
        )
        self.assertEqual(
            [source["url"] for source in report.unique_sources],
            ["https://a.example/report", "https://b.example/data"],
        )
        self.assertTrue(
            any(
                issue["issue"] == "duplicate_source_url"
                for issue in report.citation_issues
            )
        )
        self.assertIn("**alpha**", report.answer)
        self.assertIn("**beta**", report.answer)
        self.assertEqual(len(report.sections), 2)

    def test_citation_without_source(self):
        result = AgentResult(
            agent="alpha",
            answer="A bold claim [2].",
            data={"sources": [{"url": "https://a.example"}]},
        )
        report = ResultAggregator().aggregate([result])
        self.assertTrue(
            any(
                issue["issue"] == "citation_without_source"
                for issue in report.citation_issues
            )
        )

    def test_schema_issues(self):
        bad_sources = AgentResult(
            agent="alpha",
            answer="Answer.",
            data={"sources": "not-a-list"},
        )
        bad_url = AgentResult(
            agent="beta",
            answer="Answer.",
            data={"sources": [{"url": "javascript:alert(1)"}]},
        )

        report = ResultAggregator().aggregate(
            [bad_sources, bad_url]
        )
        agents = {issue["agent"] for issue in report.schema_issues}
        self.assertIn("alpha", agents)
        self.assertIn("beta", agents)
        self.assertTrue(
            any(
                "invalid_source_url" == issue["issue"]
                for issue in report.citation_issues
            )
        )


class SupervisorAggregationTests(unittest.TestCase):
    def test_final_response_includes_aggregation(self):
        tracker = Tracker()
        alpha = TimedAgent(
            "alpha",
            tracker,
            sleep=0.01,
            answer="The value is 10 [1]. The trend is rising.",
        )
        beta = TimedAgent(
            "beta",
            tracker,
            sleep=0.01,
            answer="The value is 10 [1]. The trend is not rising.",
        )
        supervisor = build([alpha, beta])

        result = supervisor.run(
            context(), agent_names=["alpha", "beta"]
        )

        aggregation = result.data["aggregation"]
        self.assertGreaterEqual(aggregation["duplicates_removed"], 1)
        self.assertEqual(len(aggregation["conflicts"]), 1)
        self.assertIn("Possible conflicting findings", result.answer)
        self.assertTrue(result.success)

    def test_correction_round_fixes_incomplete_result(self):
        class CorrectableAgent(BaseAgent):
            def __init__(self):
                super().__init__(
                    AgentConfig(name="correctable", capabilities=["fix"])
                )
                self.calls = 0

            def handle(self, context):
                self.calls += 1
                if self.calls == 1:
                    return AgentResult(
                        agent=self.name,
                        success=True,
                        answer="Leaked sk-" + "x" * 30,
                    )
                return AgentResult(
                    agent=self.name,
                    success=True,
                    answer="Clean corrected answer.",
                )

        agent = CorrectableAgent()
        supervisor = build(
            [agent],
            max_agent_retries=0,
            correction_rounds=1,
            max_concurrency=1,
        )
        events = []
        result = supervisor.run(
            context(),
            agent_names=["correctable"],
            emit=lambda name, payload: events.append(name),
        )

        self.assertEqual(agent.calls, 2)
        self.assertIn("agent_correction", events)
        self.assertIn("agent_corrected", events)
        self.assertEqual(
            result.data["steps"][0]["status"], "completed"
        )
        self.assertIn("Clean corrected answer.", result.answer)


if __name__ == "__main__":
    unittest.main()
