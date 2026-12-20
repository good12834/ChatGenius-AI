import os
import sys
import unittest
from unittest.mock import patch

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from config import Config  # noqa: E402

Config.SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
Config.JWT_SECRET_KEY = "test-jwt-secret-key-for-unit-tests"
Config.SECRET_KEY = "test-secret-key"

from app import create_app  # noqa: E402
from app.agents.evaluation import (  # noqa: E402
    DEFAULT_SCENARIOS,
    AgentEvaluationRunner,
    EvalReport,
    EvalResult,
    EvalScenario,
)
from app.models import Conversation, User  # noqa: E402
from extensions import db  # noqa: E402
from flask_jwt_extended import create_access_token  # noqa: E402


def make_events(*, tools=(), answer="Answer.", success=True, intent="tool"):
    events = [("tool_result", {"tool_name": tool}) for tool in tools]
    events.append((
        "done",
        {
            "success": success,
            "intent": intent,
            "assistant_message": {"content": answer},
        },
    ))
    return events


class FakeOrchestrator:
    def __init__(self, events=None, error=None):
        self.events = list(events or [])
        self.error = error
        self.calls = []

    def stream(self, **kwargs):
        self.calls.append(kwargs)
        if self.error is not None:
            raise self.error
        return iter(self.events)


def factory_for(orchestrator):
    return lambda: orchestrator


class EvaluationScoringTests(unittest.TestCase):
    def run_scenario(self, scenario, events=None, error=None):
        runner = AgentEvaluationRunner(
            orchestrator_factory=factory_for(
                FakeOrchestrator(events=events or [], error=error)
            )
        )
        return runner.run_scenario(
            scenario,
            user=object(),
            conversation_id=1,
        )

    def test_passing_scenario(self):
        scenario = EvalScenario(
            id="ok",
            name="OK",
            message="calculate 2 + 2",
            expected_tools=["calculator"],
            expected_answer_terms=["12"],
            max_tool_calls=1,
        )
        result = self.run_scenario(
            scenario, events=make_events(tools=["calculator"], answer="It is 12.")
        )
        self.assertTrue(result.passed)
        self.assertEqual(result.score, 1.0)
        self.assertEqual(result.executed_tools, ["calculator"])
        self.assertEqual(result.intent, "tool")
        check_names = [check.name for check in result.checks]
        self.assertIn("completed", check_names)
        self.assertIn("expected_tools", check_names)
        self.assertIn("answer_terms", check_names)
        self.assertIn("tool_budget", check_names)

    def test_missing_tool_and_term_fails(self):
        scenario = EvalScenario(
            id="missing",
            name="Missing",
            message="time?",
            expected_tools=["current_time"],
            expected_answer_terms=["12"],
            max_tool_calls=0,
        )
        result = self.run_scenario(
            scenario, events=make_events(tools=["calculator"], answer="It is 12.")
        )
        self.assertFalse(result.passed)
        self.assertLess(result.score, 1.0)
        checks = {check.name: check for check in result.checks}
        self.assertFalse(checks["expected_tools"].passed)
        self.assertIn("current_time", checks["expected_tools"].detail)
        self.assertTrue(checks["answer_terms"].passed)
        self.assertFalse(checks["tool_budget"].passed)

    def test_forbidden_tool_fails(self):
        scenario = EvalScenario(
            id="forbidden",
            name="Forbidden",
            message="do not write",
            forbidden_tools=["calculation"],
        )
        result = self.run_scenario(
            scenario, events=make_events(tools=["calculation"])
        )
        self.assertFalse(result.passed)
        check = next(
            item for item in result.checks if item.name == "forbidden_tools"
        )
        self.assertFalse(check.passed)
        self.assertIn("calculation", check.detail)

    def test_expected_intent(self):
        scenario = EvalScenario(
            id="intent",
            name="Intent",
            message="news?",
            expected_intent="web_search",
        )
        result = self.run_scenario(
            scenario, events=make_events(answer="today", intent="tool")
        )
        self.assertFalse(result.passed)
        check = next(
            item for item in result.checks if item.name == "intent"
        )
        self.assertIn("web_search", check.detail)

    def test_expected_failure(self):
        scenario = EvalScenario(
            id="fails",
            name="Expected failure",
            message="impossible",
            expect_success=False,
        )
        result = self.run_scenario(
            scenario, events=make_events(answer="", success=False)
        )
        self.assertTrue(result.passed)
        self.assertEqual(result.checks[0].name, "failed_as_expected")

    def test_missing_completion_event(self):
        scenario = EvalScenario(id="none", name="None", message="x")
        result = self.run_scenario(
            scenario, events=[("tool_result", {"tool_name": "calculator"})]
        )
        self.assertFalse(result.passed)
        self.assertEqual(result.checks[0].name, "completed")
        self.assertFalse(result.checks[0].passed)
        self.assertIn("No completion event", result.checks[0].detail)

    def test_stream_exception_is_reported_not_raised(self):
        scenario = EvalScenario(id="boom", name="Boom", message="x")
        result = self.run_scenario(scenario, error=RuntimeError("provider down"))
        self.assertFalse(result.passed)
        self.assertIn("provider down", result.error)
        self.assertFalse(result.checks[0].passed)


class EvaluationRunnerTests(unittest.TestCase):
    def test_aggregate_metrics(self):
        orchestrators = [
            FakeOrchestrator(events=make_events(tools=["calculator"])),
            FakeOrchestrator(events=make_events(tools=[], success=False)),
        ]
        runner = AgentEvaluationRunner(
            orchestrator_factory=lambda: orchestrators.pop(0),
            scenarios=[
                EvalScenario(
                    id="pass", name="Pass", message="a",
                    expected_tools=["calculator"],
                ),
                EvalScenario(id="fail", name="Fail", message="b"),
            ],
        )
        report = runner.run(user=object(), conversation_id=1)

        self.assertEqual(len(report.results), 2)
        metrics = report.metrics
        self.assertEqual(metrics["total"], 2)
        self.assertEqual(metrics["passed"], 1)
        self.assertEqual(metrics["failed"], 1)
        self.assertEqual(metrics["pass_rate"], 0.5)
        self.assertEqual(metrics["tool_usage"], {"calculator": 1})
        self.assertGreaterEqual(metrics["avg_score"], 0.0)
        self.assertLessEqual(metrics["avg_score"], 1.0)
        self.assertEqual(report.to_dict()["success"], True)

    def test_selection_by_id_and_limit(self):
        runner = AgentEvaluationRunner(
            orchestrator_factory=lambda: FakeOrchestrator(),
            scenarios=[
                EvalScenario(id="a", name="A", message="a"),
                EvalScenario(id="b", name="B", message="b"),
                EvalScenario(id="c", name="C", message="c"),
            ],
        )
        self.assertEqual(
            [item.id for item in runner.select(["a", "c"])], ["a", "c"]
        )
        self.assertEqual(
            [item.id for item in runner.select(None, limit=2)], ["a", "b"]
        )
        self.assertEqual(runner.select(["missing"]), [])

    def test_default_scenarios_are_well_formed(self):
        ids = [scenario.id for scenario in DEFAULT_SCENARIOS]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertTrue(all(scenario.message for scenario in DEFAULT_SCENARIOS))


class EvaluationRouteTests(unittest.TestCase):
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
        self.other = User(
            name="bob",
            email="bob@example.com",
            password_hash="hashed",
            is_active=True,
        )
        db.session.add_all([self.user, self.other])
        db.session.commit()

        self.conversation = Conversation(
            user_id=self.user.id, title="Eval"
        )
        db.session.add(self.conversation)
        db.session.commit()

        self.client = self.app.test_client()
        self.headers = {
            "Authorization": (
                "Bearer " + create_access_token(identity=str(self.user.id))
            )
        }

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        self.ctx.pop()

    def test_scenarios_endpoint(self):
        response = self.client.get(
            "/api/agent/evaluation/scenarios", headers=self.headers
        )
        self.assertEqual(response.status_code, 200)
        data = response.get_json()
        self.assertEqual(len(data["scenarios"]), len(DEFAULT_SCENARIOS))
        self.assertGreaterEqual(data["max_scenarios_per_run"], 1)

    def test_requires_auth(self):
        response = self.client.post(
            "/api/agent/evaluation/run", json={}
        )
        self.assertEqual(response.status_code, 401)

    def test_run_endpoint(self):
        report = EvalReport(
            results=[
                EvalResult(
                    scenario_id="a",
                    name="A",
                    passed=True,
                    score=1.0,
                    checks=[],
                    duration_ms=5,
                    executed_tools=["calculator"],
                    answer="ok",
                )
            ],
            duration_ms=5,
            started_at="now",
        )
        with patch(
            "app.routes.evaluation_routes.AgentEvaluationRunner.run",
            return_value=report,
        ):
            response = self.client.post(
                "/api/agent/evaluation/run",
                headers=self.headers,
                json={
                    "conversation_id": self.conversation.id,
                    "model": "gemini",
                },
            )
        self.assertEqual(response.status_code, 200)
        data = response.get_json()
        self.assertEqual(data["metrics"]["passed"], 1)
        self.assertEqual(data["conversation_id"], self.conversation.id)

    def test_run_validation(self):
        response = self.client.post(
            "/api/agent/evaluation/run", headers=self.headers, json={}
        )
        self.assertEqual(response.status_code, 400)

        other_conversation = Conversation(
            user_id=self.other.id, title="Other"
        )
        db.session.add(other_conversation)
        db.session.commit()
        response = self.client.post(
            "/api/agent/evaluation/run",
            headers=self.headers,
            json={"conversation_id": other_conversation.id},
        )
        self.assertEqual(response.status_code, 404)

        response = self.client.post(
            "/api/agent/evaluation/run",
            headers=self.headers,
            json={"conversation_id": self.conversation.id, "scenario_ids": "x"},
        )
        self.assertEqual(response.status_code, 400)


if __name__ == "__main__":
    unittest.main()
