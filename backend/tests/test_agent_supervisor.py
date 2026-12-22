import os
import sys
import unittest

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from config import Config  # noqa: E402

Config.SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
Config.JWT_SECRET_KEY = "test-jwt-secret-key-for-unit-tests"
Config.SECRET_KEY = "test-secret-key"

from app.agents.multi_agent.agent_config import AgentConfig  # noqa: E402
from app.agents.multi_agent.agent_context import AgentContext  # noqa: E402
from app.agents.multi_agent.agent_registry import AgentRegistry  # noqa: E402
from app.agents.multi_agent.agent_result import AgentResult  # noqa: E402
from app.agents.multi_agent.agent_supervisor import AgentSupervisor  # noqa: E402
from app.agents.multi_agent.base_agent import BaseAgent  # noqa: E402
from app import create_app  # noqa: E402
from app.models import AgentMessageRecord, User  # noqa: E402
from extensions import db  # noqa: E402
from app.agents.multi_agent.specialized.planning_agent import (  # noqa: E402
    PlanningAgent,
    plan_agents,
    plan_supervisor_steps,
)


class FakeAgent(BaseAgent):
    def __init__(self, name, capabilities=(), answer=None, fail=False):
        super().__init__(
            AgentConfig(name=name, capabilities=list(capabilities))
        )
        self.answer = answer or f"{name} answer"
        self.fail = fail
        self.calls = []

    def handle(self, context):
        self.calls.append(context.message)
        if self.fail:
            raise RuntimeError("boom")
        return AgentResult(
            agent=self.name,
            success=True,
            answer=self.answer,
            data={
                "sources": [
                    {"url": f"https://{self.name}.example/page"}
                ]
            },
            tools_used=[f"{self.name}_tool"],
        )


class FixedPlanner(BaseAgent):
    def __init__(self, plan):
        super().__init__(
            AgentConfig(name="planning", role="planner", capabilities=["plan"])
        )
        self.plan_result = list(plan)

    def handle(self, context):
        return AgentResult(
            agent=self.name,
            success=True,
            answer="plan",
            data={"agent_plan": list(self.plan_result)},
        )


class StepsPlanner(BaseAgent):
    """Planner that returns structured multi-step plans."""

    def __init__(self, steps):
        super().__init__(
            AgentConfig(name="planning", role="planner", capabilities=["plan"])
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


class AdaptivePlanner(BaseAgent):
    """Planner returning a different plan on each call."""

    def __init__(self, plans):
        super().__init__(
            AgentConfig(name="planning", role="planner", capabilities=["plan"])
        )
        self.plans = [list(plan) for plan in plans]
        self.calls = []

    def handle(self, context):
        self.calls.append(context.message)
        plan = self.plans.pop(0) if self.plans else []
        return AgentResult(
            agent=self.name,
            success=True,
            answer="plan",
            data={
                "agent_steps": [
                    {"agent": name, "task": f"task {name}"}
                    for name in plan
                ]
            },
        )


class FlakyAgent(BaseAgent):
    def __init__(self, name, failures=1, answer=None):
        super().__init__(AgentConfig(name=name, capabilities=[name]))
        self.failures = failures
        self.answer = answer or f"{name} answer"
        self.calls = []

    def handle(self, context):
        self.calls.append(context.message)
        if self.failures > 0:
            self.failures -= 1
            raise RuntimeError("temporary agent failure")
        return AgentResult(
            agent=self.name, success=True, answer=self.answer
        )


def context(message="do something"):
    return AgentContext(user_id=1, message=message)


def build_supervisor(plan=None, agents=None, **kwargs):
    registry = AgentRegistry()
    registry.register(
        FixedPlanner(plan if plan is not None else ["alpha"])
    )
    for agent in agents or [
        FakeAgent("alpha", answer="alpha answer"),
        FakeAgent("beta", answer="beta answer"),
    ]:
        registry.register(agent)
    return AgentSupervisor(registry=registry, **kwargs)


class AgentSupervisorTests(unittest.TestCase):
    def test_planning_rules(self):
        plan, reasons = plan_agents(
            "Research the latest AI news and compare sources"
        )
        self.assertEqual(plan, ["research"])
        self.assertTrue(reasons)

        plan, _ = plan_agents("Summarize this PDF document")
        self.assertEqual(plan, ["document"])

        plan, _ = plan_agents("hello")
        self.assertEqual(plan, [])

    def test_plan_uses_planning_agent(self):
        supervisor = build_supervisor(plan=["beta", "alpha"])
        self.assertEqual(supervisor.plan(context()), ["beta", "alpha"])

    def test_plan_drops_unknown_and_duplicate_agents(self):
        supervisor = build_supervisor(
            plan=["alpha", "alpha", "missing"]
        )
        self.assertEqual(supervisor.plan(context()), ["alpha"])

    def test_run_single_agent(self):
        supervisor = build_supervisor(plan=["alpha"])
        result = supervisor.run(context("hello"))

        self.assertTrue(result.success)
        self.assertEqual(result.agent, "supervisor")
        self.assertEqual(result.answer, "alpha answer")
        self.assertEqual(result.data["agent_plan"], ["alpha"])
        self.assertEqual(len(result.children), 1)
        self.assertEqual(result.tools_used, ["alpha_tool"])

    def test_run_multiple_agents_aggregates(self):
        supervisor = build_supervisor(plan=["alpha", "beta"])
        events = []
        result = supervisor.run(
            context("hello"), emit=lambda name, payload: events.append(name)
        )

        self.assertTrue(result.success)
        self.assertIn("**alpha**: alpha answer", result.answer)
        self.assertIn("**beta**: beta answer", result.answer)
        self.assertEqual(len(result.children), 2)
        self.assertEqual(
            [source["url"] for source in result.data["sources"]],
            [
                "https://alpha.example/page",
                "https://beta.example/page",
            ],
        )
        self.assertEqual(sorted(result.tools_used), ["alpha_tool", "beta_tool"])
        self.assertIn("multi_agent_plan", events)
        self.assertIn("agent_started", events)
        self.assertIn("agent_completed", events)

    def test_max_agents_cap(self):
        supervisor = build_supervisor(
            plan=["alpha", "beta", "alpha"], max_agents=1
        )
        result = supervisor.run(context())

        self.assertEqual(result.data["agent_plan"], ["alpha"])
        self.assertEqual(len(result.children), 1)

    def test_failed_agent_is_excluded(self):
        supervisor = build_supervisor(
            plan=["alpha", "beta"],
            agents=[
                FakeAgent("alpha", fail=True),
                FakeAgent("beta", answer="beta answer"),
            ],
        )
        result = supervisor.run(context())

        self.assertTrue(result.success)
        self.assertEqual(result.answer, "beta answer")
        self.assertEqual(result.data["usable_agents"], ["beta"])

    def test_all_agents_failed(self):
        supervisor = build_supervisor(
            plan=["alpha"],
            agents=[FakeAgent("alpha", fail=True)],
        )
        result = supervisor.run(context())

        self.assertFalse(result.success)
        self.assertIn("No agent produced", result.error)

    def test_leaky_answer_is_excluded(self):
        supervisor = build_supervisor(
            plan=["alpha"],
            agents=[
                FakeAgent(
                    "alpha",
                    answer="token sk-" + "b" * 30,
                )
            ],
        )
        result = supervisor.run(context())

        self.assertFalse(result.success)
        self.assertTrue(
            result.children[0].data.get("validation_issues")
        )

    def test_empty_plan_uses_fallback(self):
        fallback_calls = []

        def fallback(ctx):
            fallback_calls.append(ctx.message)
            return AgentResult(
                agent="general",
                success=True,
                answer="general answer",
                tools_used=["model_router"],
            )

        supervisor = build_supervisor(plan=[], fallback_fn=fallback)
        result = supervisor.run(context("hello"))

        self.assertTrue(result.success)
        self.assertEqual(result.answer, "general answer")
        self.assertEqual(result.agent, "general")
        self.assertEqual(fallback_calls, ["hello"])

    def test_explicit_agent_names_override_plan(self):
        supervisor = build_supervisor(plan=["alpha"])
        result = supervisor.run(context(), agent_names=["beta"])

        self.assertEqual(result.data["agent_plan"], ["beta"])
        self.assertIn("beta answer", result.answer)

    def test_task_scope_and_message_types(self):
        supervisor = build_supervisor(plan=["alpha", "beta"])
        result = supervisor.run(context(), task_id="task_demo")

        self.assertEqual(result.data["task_id"], "task_demo")

        messages = supervisor.bus.history(task_id="task_demo")
        assignments = [
            message
            for message in messages
            if message.message_type == "task_assignment"
        ]
        responses = [
            message
            for message in messages
            if message.message_type == "task_completed"
        ]
        self.assertEqual(
            {message.recipient for message in assignments},
            {"alpha", "beta"},
        )
        self.assertEqual(
            {message.sender for message in responses},
            {"alpha", "beta"},
        )
        assignment_ids = {message.message_id for message in assignments}
        self.assertTrue(
            all(
                message.reply_to in assignment_ids
                for message in responses
            )
        )
        self.assertTrue(
            all(message.user_id == 1 for message in messages)
        )

    def test_failed_agent_reports_task_failed(self):
        supervisor = build_supervisor(
            plan=["alpha"],
            agents=[FakeAgent("alpha", fail=True)],
        )
        supervisor.run(context(), task_id="task_failed")

        messages = supervisor.bus.history(task_id="task_failed")
        self.assertTrue(
            any(
                message.message_type == "task_failed"
                for message in messages
            )
        )

    # ------------------------------------------------------------------
    # Coordinator behaviour
    # ------------------------------------------------------------------
    def test_plan_steps_keeps_tasks_and_repeats(self):
        registry = AgentRegistry()
        registry.register(
            StepsPlanner([
                {"agent": "document", "task": "Extract the PDF."},
                {"agent": "research", "task": "Research the topic."},
                {"agent": "document", "task": "Write the report."},
            ])
        )
        for name in ("document", "research"):
            registry.register(FakeAgent(name))

        supervisor = AgentSupervisor(registry=registry)
        steps = supervisor.plan_steps(context("analyze this pdf and research it"))

        self.assertEqual(
            [step.agent for step in steps],
            ["document", "research", "document"],
        )
        self.assertEqual(
            [step.task for step in steps],
            ["Extract the PDF.", "Research the topic.", "Write the report."],
        )

    def test_repeated_agent_receives_prior_findings(self):
        document = FakeAgent("document", answer="PDF summary: taxes.")

        registry = AgentRegistry()
        registry.register(
            StepsPlanner([
                {"agent": "document", "task": "Extract the PDF."},
                {"agent": "document", "task": "Write the report."},
            ])
        )
        registry.register(document)

        result = AgentSupervisor(registry=registry).run(context("pdf"))

        self.assertTrue(result.success)
        self.assertEqual(len(document.calls), 2)
        self.assertIn("Task: Extract the PDF.", document.calls[0])
        self.assertIn("Task: Write the report.", document.calls[1])
        self.assertIn("Prior findings", document.calls[1])
        self.assertIn("PDF summary: taxes.", document.calls[1])

    def test_agent_retry_recovers(self):
        flaky = FlakyAgent("flaky", failures=1)

        registry = AgentRegistry()
        registry.register(FixedPlanner(["flaky"]))
        registry.register(flaky)

        events = []
        supervisor = AgentSupervisor(registry=registry)
        result = supervisor.run(
            context(), emit=lambda name, payload: events.append(name)
        )

        self.assertTrue(result.success)
        self.assertEqual(result.answer, "flaky answer")
        self.assertEqual(len(flaky.calls), 2)
        self.assertIn("agent_retry", events)
        self.assertIn("agent_completed", events)
        self.assertEqual(result.data["completeness"], "complete")

    def test_required_failure_is_partial(self):
        registry = AgentRegistry()
        registry.register(FixedPlanner(["alpha", "beta"]))
        registry.register(FakeAgent("alpha", fail=True))
        registry.register(FakeAgent("beta", answer="beta answer"))

        result = AgentSupervisor(registry=registry).run(context())

        self.assertTrue(result.success)
        self.assertEqual(result.answer, "beta answer")
        self.assertEqual(result.data["completeness"], "partial")
        self.assertEqual(
            result.data["verification"]["failed_required"], ["alpha"]
        )
        statuses = {
            step["agent"]: step["status"]
            for step in result.data["steps"]
        }
        self.assertEqual(statuses, {"alpha": "failed", "beta": "completed"})

    def test_all_required_failures_mark_failed(self):
        registry = AgentRegistry()
        registry.register(FixedPlanner(["alpha"]))
        registry.register(FakeAgent("alpha", fail=True))

        result = AgentSupervisor(registry=registry).run(context())

        self.assertFalse(result.success)
        self.assertEqual(
            result.data["verification"]["completeness"], "failed"
        )

    def test_synthesis_fn_used_for_multiple_results(self):
        calls = []

        def synthesis(ctx, findings):
            calls.append([finding.agent for finding in findings])
            return AgentResult(
                agent="supervisor",
                success=True,
                answer="Synthesized report.",
            )

        supervisor = build_supervisor(
            plan=["alpha", "beta"], synthesis_fn=synthesis
        )
        result = supervisor.run(context())

        self.assertEqual(calls, [["alpha", "beta"]])
        self.assertEqual(result.answer, "Synthesized report.")
        self.assertTrue(result.data["synthesis_used"])

    def test_synthesis_skipped_for_single_result(self):
        def synthesis(ctx, findings):
            raise AssertionError("synthesis must not run for one result")

        supervisor = build_supervisor(
            plan=["alpha"], synthesis_fn=synthesis
        )
        result = supervisor.run(context())

        self.assertEqual(result.answer, "alpha answer")
        self.assertFalse(result.data["synthesis_used"])


class SupervisorPersistenceTests(unittest.TestCase):
    def setUp(self):
        self.app = create_app()
        self.app.config.update(
            TESTING=True,
            SQLALCHEMY_DATABASE_URI="sqlite:///:memory:",
            JWT_SECRET_KEY="test-jwt-secret-key-for-unit-tests",
            SECRET_KEY="test-secret-key",
        )
        self.ctx = self.app.app_context()
        self.ctx.push()
        db.drop_all()
        db.create_all()

        self.user = User(
            name="alice",
            email="alice@example.com",
            password_hash="hashed",
            is_active=True,
        )
        db.session.add(self.user)
        db.session.commit()

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        self.ctx.pop()

    def test_messages_are_persisted_automatically(self):
        supervisor = build_supervisor(plan=["alpha"])
        supervisor.run(
            AgentContext(user_id=self.user.id, message="do the work"),
            task_id="task_persist",
        )

        rows = (
            AgentMessageRecord.query
            .filter_by(task_id="task_persist")
            .order_by(AgentMessageRecord.id.asc())
            .all()
        )
        self.assertEqual(
            [row.message_type for row in rows],
            ["task_assignment", "task_completed"],
        )
        self.assertEqual(rows[0].user_id, self.user.id)
        self.assertEqual(rows[0].recipient, "alpha")


class AdaptiveOrchestrationTests(unittest.TestCase):
    def build(self, plans, agents, **kwargs):
        registry = AgentRegistry()
        planner = AdaptivePlanner(plans)
        registry.register(planner)
        for agent in agents:
            registry.register(agent)
        kwargs.setdefault("adaptive", True)
        kwargs.setdefault("max_rounds", 3)
        return AgentSupervisor(registry=registry, **kwargs), planner

    def test_replans_from_findings(self):
        alpha = FakeAgent("alpha", answer="A found x")
        beta = FakeAgent("beta", answer="B found y")
        supervisor, planner = self.build(
            [["alpha"], ["beta"], []], [alpha, beta]
        )

        events = []
        result = supervisor.run(
            context("investigate the issue"),
            emit=lambda name, payload: events.append(name),
        )

        self.assertEqual(len(alpha.calls), 1)
        self.assertEqual(len(beta.calls), 1)
        self.assertEqual(
            result.data["agent_plan"], ["alpha", "beta"]
        )
        self.assertIn("multi_agent_plan", events)
        self.assertIn("multi_agent_replan", events)
        self.assertEqual(len(planner.calls), 3)
        self.assertIn("Findings from the agents", planner.calls[1])
        self.assertIn("A found x", planner.calls[1])

    def test_duplicate_plan_stops_the_loop(self):
        alpha = FakeAgent("alpha")
        supervisor, planner = self.build(
            [["alpha"], ["alpha"], ["alpha"]], [alpha]
        )

        result = supervisor.run(context())

        self.assertEqual(len(alpha.calls), 1)
        self.assertEqual(result.data["agent_plan"], ["alpha"])
        self.assertEqual(len(planner.calls), 2)

    def test_adaptive_is_bounded(self):
        agents = [
            FakeAgent(name) for name in ("alpha", "beta", "gamma")
        ]
        supervisor, _ = self.build(
            [["alpha"], ["beta"], ["gamma"]],
            agents,
            max_rounds=2,
        )

        result = supervisor.run(context())

        self.assertEqual(
            result.data["agent_plan"], ["alpha", "beta"]
        )
        self.assertEqual(agents[2].calls, [])

    def test_adaptive_off_by_default(self):
        alpha = FakeAgent("alpha")
        supervisor, planner = self.build(
            [["alpha"], ["beta"]], [alpha], adaptive=False
        )

        supervisor.run(context())

        self.assertEqual(len(planner.calls), 1)


class PlanningAgentTests(unittest.TestCase):
    def test_real_planning_agent(self):
        agent = PlanningAgent()
        result = agent.run(context("Research and compare React and Vue"))

        self.assertTrue(result.success)
        self.assertIn("research", result.data["agent_plan"])
        self.assertTrue(result.data["agent_plan"])
        self.assertTrue(result.data["agent_steps"])

    def test_structured_plan_for_a_report_request(self):
        steps = plan_supervisor_steps(
            "Analyze this PDF, research the latest information about its "
            "topic, compare the findings, and create a report."
        )
        agents = [step["agent"] for step in steps]

        self.assertIn("document", agents)
        self.assertIn("research", agents)
        self.assertIn("planning", agents)
        self.assertTrue(all(step["task"] for step in steps))


if __name__ == "__main__":
    unittest.main()
