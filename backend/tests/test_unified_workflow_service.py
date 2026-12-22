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
from app.agents.multi_agent.agent_result import AgentResult  # noqa: E402
from app.models import User  # noqa: E402
from app.orchestration.unified_workflow_service import (  # noqa: E402
    UnifiedWorkflowService,
)
from extensions import db  # noqa: E402
from flask_jwt_extended import create_access_token  # noqa: E402


class FakeSupervisor:
    def __init__(self):
        self.calls = []

    def run(
        self,
        context,
        *,
        agent_names=None,
        task_id=None,
        emit=None,
        cancel_event=None,
    ):
        self.calls.append({
            "message": context.message,
            "agent_names": agent_names,
            "task_id": task_id,
        })
        return AgentResult(
            agent="supervisor",
            success=True,
            answer="Unified answer.",
            data={
                "agent_plan": ["research", "data"],
                "steps": [
                    {"agent": "research", "status": "completed"},
                ],
                "sources": [{"title": "S", "url": "https://example.com"}],
                "completeness": "complete",
                "task_id": task_id,
            },
            duration_ms=12,
        )


class UnifiedWorkflowServiceTests(unittest.TestCase):
    def test_preview(self):
        preview = UnifiedWorkflowService().preview(
            "Analyze this Excel file and generate a PDF report."
        )

        self.assertIn("data", preview["classification"]["domains"])
        steps = preview["plan"]["steps"]
        self.assertTrue(steps)
        self.assertEqual(
            [step["order"] for step in steps],
            list(range(1, len(steps) + 1)),
        )
        self.assertTrue(
            all("requires_approval" in step for step in steps)
        )

    def test_preview_requires_message(self):
        with self.assertRaises(ValueError):
            UnifiedWorkflowService().preview("   ")

    def test_run_delegates_to_the_supervisor(self):
        fake = FakeSupervisor()
        service = UnifiedWorkflowService(supervisor_factory=lambda: fake)

        outcome = service.run(
            user_id=1, message="Research AI news", task_id="task_x"
        )

        self.assertTrue(outcome["success"])
        self.assertEqual(outcome["answer"], "Unified answer.")
        self.assertEqual(outcome["agents"], ["research", "data"])
        self.assertEqual(outcome["completeness"], "complete")
        self.assertEqual(fake.calls[0]["task_id"], "task_x")
        self.assertIsNone(fake.calls[0]["agent_names"])
        self.assertIn("research", outcome["classification"]["domains"])

    def test_run_forward_explicit_agents_for_single_agent_workflows(self):
        fake = FakeSupervisor()
        UnifiedWorkflowService(supervisor_factory=lambda: fake).run(
            user_id=1, message="calculate 2 + 2", agent_names=["data"]
        )
        self.assertEqual(fake.calls[0]["agent_names"], ["data"])


class UnifiedTaskRouteTests(unittest.TestCase):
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

    def test_supported_domains(self):
        response = self.client.get(
            "/api/tasks/supported", headers=self.headers
        )
        body = response.get_json()

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(body["agents"]), 8)
        self.assertIn("general", body["domains"])
        self.assertEqual(body["execution_endpoint"], "/api/agents/chat")

    def test_classify_and_plan(self):
        response = self.client.post(
            "/api/tasks/classify",
            headers=self.headers,
            json={"message": "Research AI safety and compare with my documents"},
        )
        classification = response.get_json()["classification"]
        self.assertIn("research", classification["domains"])

        response = self.client.post(
            "/api/tasks/plan",
            headers=self.headers,
            json={"message": "Analyze this Excel file and create a PDF report"},
        )
        body = response.get_json()
        self.assertEqual(response.status_code, 200)
        self.assertTrue(body["plan"]["steps"])
        self.assertEqual(
            [step["order"] for step in body["plan"]["steps"]],
            list(range(1, len(body["plan"]["steps"]) + 1)),
        )

    def test_validation(self):
        self.assertEqual(
            self.client.post(
                "/api/tasks/classify", headers=self.headers, json={}
            ).status_code,
            400,
        )
        self.assertEqual(
            self.client.post(
                "/api/tasks/classify", json={"message": "hi"}
            ).status_code,
            401,
        )
        self.assertEqual(
            self.client.post(
                "/api/tasks/plan",
                headers=self.headers,
                json={"message": "hi", "max_steps": "many"},
            ).status_code,
            400,
        )


if __name__ == "__main__":
    unittest.main()
