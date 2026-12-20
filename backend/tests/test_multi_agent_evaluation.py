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

from app import create_app  # noqa: E402
from app.agents.evaluation import EvalCheck  # noqa: E402
from app.agents.multi_agent.evaluation import (  # noqa: E402
    MultiAgentEvaluation,
    MultiAgentScenario,
)
from app.models import Conversation, User  # noqa: E402
from extensions import db  # noqa: E402


class MultiAgentEvaluationTests(unittest.TestCase):
    def setUp(self):
        self.app = create_app()
        self.app.config.update(
            TESTING=True,
            SQLALCHEMY_DATABASE_URI="sqlite:///:memory:",
            JWT_SECRET_KEY="test-jwt-secret-key-for-unit-tests",
            SECRET_KEY="test-secret-key",
            GEMINI_ENABLED=False,
            OLLAMA_ENABLED=True,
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

        self.conversation = Conversation(
            user_id=self.user.id, title="Evaluation"
        )
        db.session.add(self.conversation)
        db.session.commit()

        self.evaluation = MultiAgentEvaluation(
            user=self.user, conversation_id=self.conversation.id
        )

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        self.ctx.pop()

    def test_all_default_scenarios_pass(self):
        report = self.evaluation.run()

        failures = [
            (
                result.scenario_id,
                [
                    (check.name, check.detail)
                    for check in result.checks
                    if not check.passed
                ],
            )
            for result in report.results
            if not result.passed
        ]
        self.assertEqual(failures, [])

        metrics = report.metrics
        self.assertEqual(metrics["total"], 10)
        self.assertEqual(metrics["failed"], 0)
        self.assertEqual(metrics["pass_rate"], 1.0)

        ids = [result.scenario_id for result in report.results]
        self.assertEqual(
            ids,
            [
                "general_question",
                "research_request",
                "coding_request",
                "csv_analysis",
                "pdf_question",
                "complex_request",
                "agent_failure",
                "parallel_tasks",
                "unauthorized_action",
                "cancellation",
            ],
        )

    def test_selection_and_limit(self):
        report = self.evaluation.run(
            scenario_ids=["parallel_tasks", "cancellation"]
        )
        self.assertEqual(
            [result.scenario_id for result in report.results],
            ["parallel_tasks", "cancellation"],
        )

        limited = self.evaluation.run(limit=2)
        self.assertEqual(len(limited.results), 2)

    def test_failing_scenario_is_reported(self):
        scenario = MultiAgentScenario(
            id="deliberate_failure",
            name="Deliberate failure",
            execute=lambda: {"value": 1},
            evaluate=lambda observed: [
                EvalCheck("value_is_two", observed["value"] == 2, "got 1")
            ],
        )
        report = MultiAgentEvaluation([scenario]).run()

        result = report.results[0]
        self.assertFalse(result.passed)
        self.assertEqual(result.score, 0.0)
        self.assertEqual(result.checks[0].name, "value_is_two")
        self.assertEqual(report.metrics["failed"], 1)

    def test_raising_scenario_is_reported(self):
        def boom():
            raise RuntimeError("scenario exploded")

        scenario = MultiAgentScenario(
            id="boom",
            name="Boom",
            execute=boom,
            evaluate=lambda observed: [],
        )
        report = MultiAgentEvaluation([scenario]).run()

        result = report.results[0]
        self.assertFalse(result.passed)
        self.assertIn("scenario exploded", result.error)
        self.assertEqual(result.checks[0].name, "executed")


if __name__ == "__main__":
    unittest.main()
