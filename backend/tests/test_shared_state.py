import os
import sys
import threading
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
from app.agents.multi_agent.agent_supervisor import (  # noqa: E402
    AgentSupervisor,
)
from app.agents.multi_agent.base_agent import BaseAgent  # noqa: E402


def context(message="shared state"):
    return AgentContext(user_id=1, message=message)


class PublishingAgent(BaseAgent):
    def __init__(self, name, key, value):
        super().__init__(AgentConfig(name=name, capabilities=[name]))
        self.key = key
        self.value = value

    def handle(self, context):
        BaseAgent.publish(context, self.key, self.value)
        return AgentResult(
            agent=self.name, success=True, answer=f"{self.name} did it"
        )


class ReadingAgent(BaseAgent):
    def __init__(self, name, key):
        super().__init__(AgentConfig(name=name, capabilities=[name]))
        self.key = key
        self.seen = []

    def handle(self, context):
        self.seen.append(BaseAgent.read_shared(context, self.key))
        return AgentResult(agent=self.name, success=True, answer="read")


class Planner(BaseAgent):
    def __init__(self, plans):
        super().__init__(
            AgentConfig(name="planning", role="planner", capabilities=["plan"])
        )
        self.plans = [list(plan) for plan in plans]

    def handle(self, context):
        plan = self.plans.pop(0) if self.plans else []
        return AgentResult(
            agent=self.name,
            success=True,
            answer="plan",
            data={
                "agent_steps": [
                    {"agent": name, "task": f"task {name}"} for name in plan
                ]
            },
        )


class SharedStateTests(unittest.TestCase):
    def test_publish_read_and_bounds(self):
        ctx = context()

        ctx.publish("note", "x" * 9000)
        self.assertEqual(len(ctx.shared("note")), 4000)

        ctx.publish("small", {"a": 1})
        self.assertEqual(ctx.shared("small"), {"a": 1})

        ctx.publish("big", {"data": "y" * 9000})
        self.assertIsInstance(ctx.shared("big"), str)

        ctx.append_shared("items", 1)
        ctx.append_shared("items", 2)
        self.assertEqual(ctx.shared("items"), [1, 2])

        self.assertIn("items", ctx.shared_snapshot())
        self.assertEqual(ctx.shared("missing", "default"), "default")

    def test_key_count_is_bounded(self):
        ctx = context()
        for index in range(120):
            ctx.publish(f"key_{index}", index)

        snapshot = ctx.shared_snapshot()
        self.assertEqual(len(snapshot), 100)
        self.assertNotIn("key_0", snapshot)
        self.assertIn("key_119", snapshot)

    def test_child_shares_state_and_lock(self):
        ctx = context()
        ctx.publish("a", 1)

        child = ctx.child()

        self.assertIs(child.shared_state, ctx.shared_state)
        self.assertIs(child.shared_state_lock, ctx.shared_state_lock)

        child.publish("b", 2)
        self.assertEqual(ctx.shared("b"), 2)

    def test_thread_safety(self):
        ctx = context()

        def worker():
            for index in range(100):
                ctx.append_shared("log", index, limit=1000)

        threads = [
            threading.Thread(target=worker) for _ in range(8)
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

        self.assertEqual(len(ctx.shared("log")), 800)

    def test_supervisor_publishes_findings(self):
        ctx = context()
        registry = AgentRegistry()
        registry.register(Planner([["alpha", "beta"]]))
        registry.register(PublishingAgent("alpha", "artifact", {"value": 42}))
        registry.register(PublishingAgent("beta", "artifact2", "done"))

        result = AgentSupervisor(registry=registry).run(ctx)

        findings = ctx.shared("findings")
        self.assertEqual(len(findings), 2)
        self.assertEqual(
            {item["agent"] for item in findings}, {"alpha", "beta"}
        )
        self.assertIn("findings", result.data["shared_state"]["keys"])
        self.assertEqual(result.data["shared_state"]["findings"], 2)

    def test_later_round_reads_shared_state(self):
        reader = ReadingAgent("beta", "artifact")
        registry = AgentRegistry()
        registry.register(Planner([["alpha"], ["beta"]]))
        registry.register(
            PublishingAgent("alpha", "artifact", "from round one")
        )
        registry.register(reader)

        AgentSupervisor(
            registry=registry, adaptive=True, max_rounds=2
        ).run(context())

        self.assertEqual(reader.seen, ["from round one"])


if __name__ == "__main__":
    unittest.main()
