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

from app.agents.multi_agent.agent_communication import (  # noqa: E402
    AgentCommunicationBus,
)
from app.agents.multi_agent.agent_config import AgentConfig  # noqa: E402
from app.agents.multi_agent.agent_context import AgentContext  # noqa: E402
from app.agents.multi_agent.agent_dispatcher import (  # noqa: E402
    AgentDispatcher,
    NoAgentAvailable,
    UnknownAgentError,
)
from app.agents.multi_agent.agent_registry import AgentRegistry  # noqa: E402
from app.agents.multi_agent.agent_result import AgentResult  # noqa: E402
from app.agents.multi_agent.agent_validator import AgentValidator  # noqa: E402
from app.agents.multi_agent.base_agent import BaseAgent  # noqa: E402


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
            raise RuntimeError("secret internal detail")
        return AgentResult(
            agent=self.name,
            success=True,
            answer=self.answer,
            tools_used=["calculator"],
        )


def context(message="hello"):
    return AgentContext(user_id=1, message=message)


class AgentDispatcherTests(unittest.TestCase):
    def setUp(self):
        self.registry = AgentRegistry()
        self.alpha = self.registry.register(
            FakeAgent("alpha", ["python", "code"], answer="alpha answer")
        )
        self.beta = self.registry.register(
            FakeAgent("beta", ["research"], answer="beta answer")
        )
        self.bus = AgentCommunicationBus()
        self.dispatcher = AgentDispatcher(
            self.registry, bus=self.bus, validator=AgentValidator()
        )

    def test_explicit_selection(self):
        agent, score = self.dispatcher.select(context(), "alpha")
        self.assertIs(agent, self.alpha)
        self.assertEqual(score, 1.0)

    def test_unknown_agent(self):
        with self.assertRaises(UnknownAgentError):
            self.dispatcher.select(context(), "missing")

    def test_auto_selection(self):
        agent, score = self.dispatcher.select(context("python code help"))
        self.assertIs(agent, self.alpha)
        self.assertGreater(score, 0)

    def test_no_match(self):
        with self.assertRaises(NoAgentAvailable):
            self.dispatcher.select(context("nothing relevant"))

    def test_dispatch_records_request_and_response(self):
        result = self.dispatcher.dispatch(context("research this"), "beta")

        self.assertTrue(result.success)
        self.assertEqual(result.answer, "beta answer")
        self.assertEqual(result.data["selection_score"], 1.0)

        request, response = self.bus.history()
        self.assertEqual(request.kind, "request")
        self.assertEqual(request.recipient, "beta")
        self.assertEqual(response.kind, "response")
        self.assertEqual(response.sender, "beta")
        self.assertEqual(
            response.correlation_id, request.correlation_id
        )
        self.assertEqual(response.reply_to, request.message_id)

    def test_agent_exception_becomes_failure_without_leaking(self):
        failing = self.registry.register(
            FakeAgent("gamma", ["explode"], fail=True), replace=True
        )
        result = self.dispatcher.dispatch(context("explode"), "gamma")

        self.assertFalse(result.success)
        self.assertNotIn("secret internal detail", result.error or "")
        self.assertEqual(len(failing.calls), 1)

    def test_validator_issues_are_attached(self):
        leaky = self.registry.register(
            FakeAgent(
                "leaky",
                ["leak"],
                answer="key is AIza" + "a" * 30,
            ),
            replace=True,
        )
        result = self.dispatcher.dispatch(context("leak"), "leaky")

        self.assertTrue(leaky)
        self.assertIn("validation_issues", result.data)
        self.assertTrue(
            any(
                "credential" in issue
                for issue in result.data["validation_issues"]
            )
        )


if __name__ == "__main__":
    unittest.main()
