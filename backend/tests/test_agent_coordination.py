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

from app.agents.multi_agent.agent_config import AgentConfig  # noqa: E402
from app.agents.multi_agent.agent_context import (  # noqa: E402
    AgentContext,
    MAX_SHARED_KEYS,
)
from app.agents.multi_agent.agent_coordination import (  # noqa: E402
    CoordinationTrace,
    MAX_CONFLICT_RECORDS,
    MAX_TIMELINE_EVENTS,
    normalize_recommendation,
    resolve_delegation_target,
)
from app.agents.multi_agent.agent_registry import AgentRegistry  # noqa: E402
from app.agents.multi_agent.agent_result import AgentResult  # noqa: E402
from app.agents.multi_agent.agent_supervisor import (  # noqa: E402
    AgentSupervisor,
)
from app.agents.multi_agent.base_agent import BaseAgent  # noqa: E402


class FakePlanner(BaseAgent):
    def __init__(self, steps):
        super().__init__(
            AgentConfig(
                name="planning",
                role="planner",
                capabilities=["plan"],
            )
        )
        self.steps = list(steps)

    def handle(self, context):
        return AgentResult(
            agent=self.name,
            success=True,
            answer="plan",
            data={
                "agent_plan": [step["agent"] for step in self.steps],
                "agent_steps": list(self.steps),
            },
        )


class RecordingAgent(BaseAgent):
    def __init__(
        self,
        name,
        *,
        capabilities=(),
        answer=None,
        recommendations=None,
        fail_times=0,
        on_run=None,
        sleep=0.0,
        data=None,
    ):
        super().__init__(
            AgentConfig(
                name=name,
                capabilities=list(capabilities or [name]),
            )
        )
        self.answer = answer or f"{name} answer"
        self.recommendations = recommendations
        self.fail_times = fail_times
        self.on_run = on_run
        self.sleep = sleep
        self.extra_data = dict(data or {})
        self.calls = []

    def handle(self, context):
        self.calls.append(context.message)
        if self.on_run:
            self.on_run()
        if self.sleep:
            time.sleep(self.sleep)
        if self.fail_times > 0:
            self.fail_times -= 1
            raise RuntimeError("temporary failure")
        payload = dict(self.extra_data)
        if self.recommendations is not None:
            payload["recommended_agents"] = list(self.recommendations)
        return AgentResult(
            agent=self.name,
            success=True,
            answer=self.answer,
            data=payload,
        )


class DisabledAgent(RecordingAgent):
    def __init__(self, name):
        super().__init__(name)
        self.config.enabled = False


def context(message="coordinate the work"):
    return AgentContext(user_id=1, message=message)


def build(steps, agents, **kwargs):
    registry = AgentRegistry()
    if steps is not None:
        registry.register(FakePlanner(steps))
    for agent in agents:
        registry.register(agent)
    kwargs.setdefault("max_agent_retries", 0)
    kwargs.setdefault("correction_rounds", 0)
    return AgentSupervisor(registry=registry, **kwargs), registry


class DelegationValidationTests(unittest.TestCase):
    def test_normalize_recommendation(self):
        self.assertEqual(
            normalize_recommendation("  Beta "), {"agent": "Beta"}
        )
        self.assertEqual(normalize_recommendation("   "), None)
        self.assertEqual(normalize_recommendation(None), None)
        self.assertEqual(normalize_recommendation(42), None)
        self.assertEqual(normalize_recommendation({}), None)

        normalized = normalize_recommendation({
            "agent": "beta",
            "capability": "data_analysis",
            "task": "t" * 5000,
            "reason": "r" * 500,
        })
        self.assertEqual(normalized["agent"], "beta")
        self.assertEqual(normalized["capability"], "data_analysis")
        self.assertEqual(len(normalized["task"]), 2000)
        self.assertEqual(len(normalized["reason"]), 300)

    def test_resolve_target_rejects_unknown_disabled_and_bad_capability(self):
        registry = AgentRegistry()
        registry.register(
            RecordingAgent("data", capabilities=["data_analysis"])
        )
        registry.register(DisabledAgent("off"))

        self.assertEqual(
            resolve_delegation_target({"agent": "missing"}, registry),
            (None, "Unknown agent: missing"),
        )
        self.assertEqual(
            resolve_delegation_target({"agent": "off"}, registry),
            (None, "Agent is disabled: off"),
        )
        self.assertEqual(
            resolve_delegation_target(
                {"agent": "data", "capability": "web_search"}, registry
            ),
            (None, "Agent data does not provide capability web_search"),
        )
        self.assertEqual(
            resolve_delegation_target(
                {"capability": "not_a_capability"}, registry
            ),
            (None, "No agent provides capability: not_a_capability"),
        )
        self.assertEqual(
            resolve_delegation_target({"capability": "data_analysis"}, registry),
            ("data", None),
        )

    def test_trace_is_bounded_and_aggregates_summary(self):
        trace = CoordinationTrace()
        for index in range(MAX_TIMELINE_EVENTS + 20):
            trace.record_event("tick", index=index)

        trace.record_delegation(
            source_agent="alpha",
            target_agent="beta",
            status="accepted",
        )
        trace.record_delegation(
            source_agent="alpha",
            target_agent="missing",
            status="rejected",
            rejection_reason="Unknown agent",
        )
        trace.record_decision("plan", "planned")
        conflict = {
            "agents": ["alpha", "beta"],
            "left": "Claim A.",
            "right": "Not Claim A.",
            "signal": "negation_contrast",
        }
        trace.record_conflict(conflict)
        trace.record_conflict(
            conflict,
            resolution="evidence_requested",
            evidence_agent="research",
        )
        # Final aggregation flagging must not downgrade an evidence request.
        trace.record_conflict(conflict)

        payload = trace.to_dict()
        self.assertEqual(len(payload["timeline"]), MAX_TIMELINE_EVENTS)
        self.assertEqual(payload["summary"]["accepted_delegations"], 1)
        self.assertEqual(payload["summary"]["rejected_delegations"], 1)
        self.assertEqual(payload["summary"]["conflicts"], 1)
        self.assertEqual(
            payload["conflicts"][0]["resolution"], "evidence_requested"
        )
        self.assertEqual(
            payload["conflicts"][0]["evidence_agent"], "research"
        )

    def test_trace_conflict_records_are_bounded(self):
        trace = CoordinationTrace()
        for index in range(MAX_CONFLICT_RECORDS + 10):
            trace.record_conflict({
                "agents": ["a", "b"],
                "left": f"left {index}",
                "right": f"right {index}",
            })
        self.assertEqual(
            len(trace.to_dict()["conflicts"]), MAX_CONFLICT_RECORDS
        )


class DynamicDelegationTests(unittest.TestCase):
    def test_accepted_delegation_runs_recommended_agent(self):
        alpha = RecordingAgent(
            "alpha",
            answer="alpha found the key fact",
            recommendations=[{
                "agent": "beta",
                "task": "Analyze the fact from alpha",
                "reason": "needs data analysis",
            }],
        )
        beta = RecordingAgent("beta", answer="beta analyzed it")
        supervisor, _ = build([{"agent": "alpha"}], [alpha, beta])

        events = []
        result = supervisor.run(
            context(),
            emit=lambda name, payload: events.append((name, payload)),
        )

        self.assertTrue(result.success)
        self.assertEqual(len(alpha.calls), 1)
        self.assertEqual(len(beta.calls), 1)
        self.assertIn("Task: Analyze the fact from alpha", beta.calls[0])
        self.assertIn("alpha found the key fact", beta.calls[0])
        self.assertEqual(
            [step["agent"] for step in result.data["steps"]],
            ["alpha", "beta"],
        )
        delegated_step = result.data["steps"][1]
        self.assertEqual(delegated_step["delegated_by"], "alpha")
        self.assertEqual(delegated_step["depends_on"], ["step_1"])

        coordination = result.data["coordination"]
        self.assertEqual(coordination["summary"]["accepted_delegations"], 1)
        accepted = [
            item
            for item in coordination["delegations"]
            if item["status"] == "accepted"
        ][0]
        self.assertEqual(accepted["source_agent"], "alpha")
        self.assertEqual(accepted["target_agent"], "beta")
        self.assertIn("agent_delegated", [name for name, _ in events])

    def test_capability_based_delegation_uses_registry(self):
        alpha = RecordingAgent(
            "alpha",
            recommendations=[{
                "capability": "data_analysis",
                "task": "Run the numbers",
            }],
        )
        data = RecordingAgent("data", capabilities=["data_analysis"])
        supervisor, _ = build([{"agent": "alpha"}], [alpha, data])

        result = supervisor.run(context())

        self.assertEqual(len(data.calls), 1)
        self.assertEqual(
            result.data["coordination"]["delegations"][0]["capability"],
            "data_analysis",
        )
        self.assertEqual(
            result.data["coordination"]["delegations"][0]["target_agent"],
            "data",
        )

    def test_invalid_delegations_are_rejected_and_never_executed(self):
        alpha = RecordingAgent(
            "alpha",
            recommendations=[
                {"agent": "missing", "task": "do something"},
                {"agent": "off", "task": "do something else"},
                {"capability": "nope", "task": "impossible"},
            ],
        )
        off = DisabledAgent("off")
        supervisor, _ = build([{"agent": "alpha"}], [alpha, off])

        events = []
        result = supervisor.run(
            context(),
            emit=lambda name, payload: events.append(name),
        )

        self.assertTrue(result.success)
        self.assertEqual(off.calls, [])
        coordination = result.data["coordination"]
        self.assertEqual(coordination["summary"]["accepted_delegations"], 0)
        self.assertEqual(coordination["summary"]["rejected_delegations"], 3)
        reasons = [
            item["rejection_reason"]
            for item in coordination["delegations"]
        ]
        self.assertIn("Unknown agent: missing", reasons)
        self.assertIn("Agent is disabled: off", reasons)
        self.assertIn("No agent provides capability: nope", reasons)
        self.assertEqual(events.count("agent_delegation_rejected"), 3)

    def test_delegation_is_bounded(self):
        alpha = RecordingAgent(
            "alpha",
            recommendations=[{"agent": "beta", "task": "one"}],
        )
        beta = RecordingAgent(
            "beta",
            recommendations=[{"agent": "gamma", "task": "two"}],
        )
        gamma = RecordingAgent(
            "gamma",
            recommendations=[{"agent": "delta", "task": "three"}],
        )
        delta = RecordingAgent("delta")
        supervisor, _ = build(
            [{"agent": "alpha"}],
            [alpha, beta, gamma, delta],
            max_delegations=2,
        )

        result = supervisor.run(context())

        self.assertEqual(len(beta.calls), 1)
        self.assertEqual(len(gamma.calls), 1)
        self.assertEqual(delta.calls, [])
        summary = result.data["coordination"]["summary"]
        self.assertEqual(summary["accepted_delegations"], 2)
        self.assertEqual(summary["rejected_delegations"], 1)
        rejected = [
            item
            for item in result.data["coordination"]["delegations"]
            if item["status"] == "rejected"
        ][0]
        self.assertEqual(rejected["rejection_reason"], "Delegation limit reached.")

    def test_unavailable_agent_does_not_cause_endless_delegation(self):
        broken = RecordingAgent("broken", fail_times=99)
        alpha = RecordingAgent(
            "alpha",
            recommendations=[
                {"agent": "broken", "task": "first task"},
                {"agent": "broken", "task": "second task"},
                {"agent": "broken", "task": "third task"},
            ],
        )
        supervisor, _ = build(
            [
                {"agent": "broken"},
                {
                    "agent": "alpha",
                    "depends_on": ["step_1"],
                    "allow_failed_dependencies": True,
                },
            ],
            [alpha, broken],
            max_delegations=5,
        )

        result = supervisor.run(context())

        self.assertEqual(len(broken.calls), 1)
        coordination = result.data["coordination"]
        self.assertEqual(coordination["summary"]["accepted_delegations"], 0)
        self.assertEqual(coordination["summary"]["rejected_delegations"], 3)
        for item in coordination["delegations"]:
            self.assertEqual(item["status"], "rejected")
            self.assertIn(
                "unavailable", item["rejection_reason"].lower()
            )

    def test_cancellation_prevents_new_delegation(self):
        cancel = threading.Event()
        alpha = RecordingAgent(
            "alpha",
            on_run=cancel.set,
            recommendations=[{"agent": "beta", "task": "should not run"}],
        )
        beta = RecordingAgent("beta")
        supervisor, _ = build([{"agent": "alpha"}], [alpha, beta])

        result = supervisor.run(context(), cancel_event=cancel)

        self.assertEqual(beta.calls, [])
        coordination = result.data["coordination"]
        self.assertEqual(coordination["summary"]["accepted_delegations"], 0)
        rejected = [
            item
            for item in coordination["delegations"]
            if item["status"] == "rejected"
        ]
        self.assertTrue(rejected)
        self.assertEqual(rejected[0]["rejection_reason"], "Cancelled.")

    def test_duplicate_delegation_is_rejected(self):
        alpha = RecordingAgent(
            "alpha",
            recommendations=[
                {"agent": "beta", "task": "same task"},
                {"agent": "beta", "task": "same task"},
            ],
        )
        beta = RecordingAgent("beta")
        supervisor, _ = build([{"agent": "alpha"}], [alpha, beta])

        result = supervisor.run(context())

        self.assertEqual(len(beta.calls), 1)
        rejected = [
            item
            for item in result.data["coordination"]["delegations"]
            if item["status"] == "rejected"
        ]
        self.assertEqual(
            [item["rejection_reason"] for item in rejected],
            ["Duplicate delegation."],
        )

    def test_delegation_can_be_disabled(self):
        alpha = RecordingAgent(
            "alpha",
            recommendations=[{"agent": "beta", "task": "follow up"}],
        )
        beta = RecordingAgent("beta")
        supervisor, _ = build(
            [{"agent": "alpha"}],
            [alpha, beta],
            allow_delegation=False,
        )

        result = supervisor.run(context())

        self.assertEqual(beta.calls, [])
        self.assertEqual(
            result.data["coordination"]["delegations"], []
        )


class ParallelCoordinationTests(unittest.TestCase):
    def test_independent_agents_run_in_parallel(self):
        lock = threading.Lock()
        active = {"now": 0, "max": 0}

        def make_enter():
            def enter():
                with lock:
                    active["now"] += 1
                    active["max"] = max(active["max"], active["now"])
            return enter

        class SlowAgent(RecordingAgent):
            def handle(self, context):
                self.calls.append(context.message)
                with lock:
                    active["now"] += 1
                    active["max"] = max(active["max"], active["now"])
                try:
                    time.sleep(0.15)
                    return AgentResult(
                        agent=self.name,
                        success=True,
                        answer=f"{self.name} answer",
                    )
                finally:
                    with lock:
                        active["now"] -= 1

        a = SlowAgent("a")
        b = SlowAgent("b")
        supervisor, _ = build(
            [{"agent": "a"}, {"agent": "b"}],
            [a, b],
            max_concurrency=2,
        )

        result = supervisor.run(context())

        self.assertTrue(result.success)
        self.assertEqual(active["max"], 2)
        self.assertEqual(len(a.calls), 1)
        self.assertEqual(len(b.calls), 1)

    def test_dependent_agent_waits_for_required_findings(self):
        order = []
        a = RecordingAgent(
            "a",
            answer="A finding",
            on_run=lambda: order.append("a"),
            sleep=0.05,
        )
        b = RecordingAgent(
            "b",
            on_run=lambda: order.append("b"),
        )
        supervisor, _ = build(
            [
                {"agent": "a", "task": "first"},
                {
                    "agent": "b",
                    "task": "second",
                    "depends_on": ["step_1"],
                },
            ],
            [a, b],
            max_concurrency=2,
        )

        result = supervisor.run(context())

        self.assertEqual(order, ["a", "b"])
        self.assertIn("A finding", b.calls[0])
        graph = result.data["coordination"]["dependency_graph"]
        self.assertEqual(
            graph[1]["depends_on"], ["step_1"]
        )


class ConflictCoordinationTests(unittest.TestCase):
    def make_conflicting(self):
        alpha = RecordingAgent(
            "alpha",
            answer="Solar output is 10 MW. The efficiency is high.",
        )
        beta = RecordingAgent(
            "beta",
            answer="Solar output is 10 MW. The efficiency is not high.",
        )
        return alpha, beta

    def test_conflicts_detected_and_published_to_shared_state(self):
        alpha, beta = self.make_conflicting()
        supervisor, _ = build(
            [{"agent": "alpha"}, {"agent": "beta"}],
            [alpha, beta],
            evidence_requests=0,
        )
        ctx = context()

        result = supervisor.run(ctx)

        coordination = result.data["coordination"]
        self.assertEqual(coordination["summary"]["conflicts"], 1)
        conflict = coordination["conflicts"][0]
        self.assertEqual(conflict["resolution"], "flagged_for_human_review")
        self.assertIn("Possible conflicting findings", result.answer)
        shared_conflicts = ctx.shared("conflicts")
        self.assertTrue(shared_conflicts)
        self.assertGreaterEqual(ctx.shared_version("conflicts"), 1)
        self.assertIn(
            "conflicts", result.data["shared_state"]["versions"]
        )

    def test_additional_evidence_requested_from_independent_specialist(self):
        alpha, beta = self.make_conflicting()
        research = RecordingAgent(
            "research",
            capabilities=["web_search", "research"],
            answer="Independent verification supports one claim with evidence.",
        )
        supervisor, _ = build(
            [{"agent": "alpha"}, {"agent": "beta"}],
            [alpha, beta, research],
            evidence_requests=1,
        )

        events = []
        result = supervisor.run(
            context(),
            emit=lambda name, payload: events.append((name, payload)),
        )

        self.assertEqual(len(research.calls), 1)
        self.assertIn("Verify conflicting findings", research.calls[0])
        self.assertIn("agent_evidence_requested", [n for n, _ in events])
        evidence_steps = [
            step
            for step in result.data["steps"]
            if step["delegated_by"] == "supervisor"
        ]
        self.assertEqual(len(evidence_steps), 1)
        self.assertFalse(evidence_steps[0]["required"])
        conflict = result.data["coordination"]["conflicts"][0]
        self.assertEqual(conflict["resolution"], "evidence_requested")
        self.assertEqual(conflict["evidence_agent"], "research")

    def test_evidence_request_is_skipped_without_independent_agent(self):
        alpha, beta = self.make_conflicting()
        supervisor, _ = build(
            [{"agent": "alpha"}, {"agent": "beta"}],
            [alpha, beta],
            evidence_requests=1,
        )

        result = supervisor.run(context())

        self.assertEqual(len(alpha.calls), 1)
        self.assertEqual(len(beta.calls), 1)
        self.assertEqual(len(result.data["steps"]), 2)
        decisions = result.data["coordination"]["decisions"]
        self.assertTrue(
            any(item["action"] == "skip_evidence" for item in decisions)
        )
        conflict = result.data["coordination"]["conflicts"][0]
        self.assertEqual(conflict["resolution"], "flagged_for_human_review")


class SharedStateVersioningTests(unittest.TestCase):
    def test_versioned_updates_increment_and_survive_children(self):
        ctx = context()
        self.assertEqual(ctx.publish_versioned("plan", {"v": 1}), 1)
        self.assertEqual(ctx.publish_versioned("plan", {"v": 2}), 2)
        self.assertEqual(ctx.shared("plan"), {"v": 2})
        self.assertEqual(ctx.shared_version("plan"), 2)

        child = ctx.child()
        self.assertEqual(child.shared_version("plan"), 2)
        self.assertEqual(child.publish_versioned("plan", {"v": 3}), 3)
        self.assertEqual(ctx.shared_version("plan"), 3)

    def test_publish_finding_versions_per_source_agent(self):
        ctx = context()
        first = ctx.publish_finding({
            "agent": "alpha",
            "answer": "one",
            "status": "completed",
        })
        second = ctx.publish_finding({
            "agent": "alpha",
            "answer": "two",
            "status": "completed",
        })
        other = ctx.publish_finding({
            "agent": "beta",
            "answer": "three",
            "status": "completed",
        })

        self.assertEqual(first["version"], 1)
        self.assertEqual(second["version"], 2)
        self.assertEqual(other["version"], 1)
        self.assertEqual(second["source_agent"], "alpha")
        findings = ctx.shared("findings")
        self.assertEqual(len(findings), 3)
        self.assertEqual(findings[-1]["agent"], "beta")

    def test_shared_state_limits_remain_enforced(self):
        ctx = context()
        for index in range(MAX_SHARED_KEYS + 25):
            ctx.publish_versioned(f"key_{index}", index)

        snapshot = ctx.shared_snapshot()
        self.assertEqual(len(snapshot), MAX_SHARED_KEYS)
        self.assertNotIn("key_0", snapshot)
        self.assertNotIn("key_0", ctx.shared_versions_snapshot())
        self.assertIn(f"key_{MAX_SHARED_KEYS + 24}", snapshot)

        for index in range(70):
            ctx.publish_finding({
                "agent": "alpha",
                "answer": f"finding {index}",
            })
        self.assertEqual(len(ctx.shared("findings")), 50)

        ctx.publish("huge", "x" * 9000)
        self.assertEqual(len(ctx.shared("huge")), 4000)


class SupervisorDecisionObservabilityTests(unittest.TestCase):
    def test_decisions_and_timeline_record_retry_and_circuit_break(self):
        flaky = RecordingAgent("flaky", fail_times=1)
        supervisor, _ = build(
            [{"agent": "flaky"}],
            [flaky],
            max_agent_retries=1,
        )

        result = supervisor.run(context())

        coordination = result.data["coordination"]
        actions = [item["action"] for item in coordination["decisions"]]
        self.assertIn("plan", actions)
        self.assertIn("retry", actions)
        self.assertIn("stop", actions)
        timeline_events = [
            item["event"] for item in coordination["timeline"]
        ]
        self.assertIn("multi_agent_plan", timeline_events)
        self.assertIn("agent_retry", timeline_events)
        self.assertIn("agent_completed", timeline_events)
        self.assertIn("supervisor_completed", timeline_events)

        broken = RecordingAgent("broken", fail_times=99)
        supervisor, _ = build(
            [{"agent": "broken"}],
            [broken],
            max_agent_retries=0,
        )
        result = supervisor.run(context())
        actions = [
            item["action"]
            for item in result.data["coordination"]["decisions"]
        ]
        self.assertIn("circuit_break", actions)

    def test_dependency_graph_records_plan_and_delegation(self):
        alpha = RecordingAgent(
            "alpha",
            recommendations=[{"agent": "beta", "task": "follow up"}],
        )
        beta = RecordingAgent("beta")
        supervisor, _ = build([{"agent": "alpha"}], [alpha, beta])

        result = supervisor.run(context())

        graph = result.data["coordination"]["dependency_graph"]
        self.assertEqual(
            [(item["step_id"], item["agent"]) for item in graph],
            [("step_1", "alpha"), ("step_2", "beta")],
        )
        self.assertEqual(graph[1]["depends_on"], ["step_1"])
        self.assertEqual(graph[1]["delegated_by"], "alpha")
        self.assertEqual(
            result.data["coordination"]["summary"]["timeline_events"] > 0,
            True,
        )


if __name__ == "__main__":
    unittest.main()
