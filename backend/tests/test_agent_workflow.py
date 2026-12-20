import os
import sys
import tempfile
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
from app.agents.multi_agent.agent_result import AgentResult  # noqa: E402
from app.agents.multi_agent.agent_supervisor import (  # noqa: E402
    AgentSupervisor,
)
from app.models import (  # noqa: E402
    Conversation,
    GeneratedReport,
    KnowledgeBase,
    Message,
    User,
)
from app.services.agent_run_store import AgentRunControl  # noqa: E402
from app.services.pdf_generation_service import (  # noqa: E402
    PdfGenerationError,
)
from extensions import db  # noqa: E402
from flask_jwt_extended import create_access_token  # noqa: E402


def fake_result(answer="Sales grew 12% and the market is expanding.", success=True):
    return AgentResult(
        agent="supervisor",
        success=success,
        answer=answer,
        data={
            "agent_plan": ["data", "research"],
            "steps": [
                {
                    "step_id": "step_1",
                    "agent": "data",
                    "task": "Analyze the Excel file.",
                    "status": "completed",
                    "attempts": 1,
                    "duration_ms": 10,
                    "error": None,
                    "depends_on": [],
                },
                {
                    "step_id": "step_2",
                    "agent": "research",
                    "task": "Research market trends.",
                    "status": "completed" if success else "failed",
                    "attempts": 1,
                    "duration_ms": 20,
                    "error": None if success else "research failed",
                    "depends_on": [],
                },
            ],
            "verification": {
                "completeness": "complete" if success else "failed",
                "required_steps": 2,
                "completed_required": 2 if success else 1,
                "failed_required": [] if success else ["research"],
            },
            "sources": [
                {"title": "Market report", "url": "https://example.com/m"}
            ],
            "aggregation": {
                "conflicts": [],
                "citation_issues": [],
                "schema_issues": [],
                "duplicates_removed": 1,
            },
        },
        children=[
            AgentResult(
                agent="data",
                success=True,
                answer="Revenue averages 20.",
                tools_used=["data_analysis"],
            ),
            AgentResult(
                agent="research",
                success=success,
                answer="The market is growing." if success else "",
                error=None if success else "research failed",
                tools_used=["research"],
            ),
        ],
        duration_ms=30,
    )


class AgentWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.app = create_app()
        self.app.config.update(
            TESTING=True,
            SQLALCHEMY_DATABASE_URI="sqlite:///:memory:",
            JWT_SECRET_KEY="test-jwt-secret-key-for-unit-tests",
            SECRET_KEY="test-secret-key",
            REPORT_FOLDER=self.temp_dir.name,
            GEMINI_ENABLED=False,
            OLLAMA_ENABLED=True,
        )
        self.ctx = self.app.app_context()
        self.ctx.push()
        db.drop_all()
        db.create_all()
        AgentRunControl.reset()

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
            user_id=self.user.id, title="New Chat"
        )
        self.knowledge_base = KnowledgeBase(
            user_id=self.user.id, name="Company docs"
        )
        db.session.add_all([self.conversation, self.knowledge_base])
        db.session.commit()

        self.client = self.app.test_client()
        self.headers = {
            "Authorization": (
                "Bearer " + create_access_token(identity=str(self.user.id))
            )
        }

    def tearDown(self):
        AgentRunControl.reset()
        db.session.remove()
        db.drop_all()
        self.ctx.pop()
        self.temp_dir.cleanup()

    def _workflow(self, **overrides):
        body = {
            "conversation_id": self.conversation.id,
            "message": (
                "Analyze my uploaded sales Excel file, research current "
                "market trends, compare the findings with my company "
                "knowledge base, and generate a professional PDF report."
            ),
        }
        body.update(overrides)
        return self.client.post(
            "/api/agents/workflow", headers=self.headers, json=body
        )

    def test_workflow_generates_downloadable_pdf(self):
        with patch.object(
            AgentSupervisor, "run", return_value=fake_result()
        ):
            response = self._workflow(
                knowledge_base_id=self.knowledge_base.id
            )

        self.assertEqual(response.status_code, 201)
        data = response.get_json()
        self.assertTrue(data["success"])
        self.assertEqual(data["knowledge_comparison"], "included")
        self.assertEqual(data["knowledge_base_id"], self.knowledge_base.id)
        self.assertEqual(data["completeness"], "complete")
        self.assertIsNotNone(data["report"]["id"])
        self.assertGreater(data["report"]["size_bytes"], 500)
        self.assertEqual(
            data["report"]["download_url"],
            f"/api/agents/reports/{data['report']['id']}",
        )

        report = db.session.get(GeneratedReport, data["report"]["id"])
        self.assertEqual(report.user_id, self.user.id)
        self.assertEqual(report.report_type, "multi_agent")
        self.assertTrue(os.path.isfile(report.file_path))

        messages = Message.query.filter_by(
            conversation_id=self.conversation.id
        ).order_by(Message.id).all()
        self.assertEqual(
            [message.role for message in messages], ["user", "assistant"]
        )
        self.assertIn(
            f"/api/agents/reports/{report.id}", messages[1].content
        )

        download = self.client.get(
            f"/api/agents/reports/{report.id}", headers=self.headers
        )
        self.assertEqual(download.status_code, 200)
        self.assertEqual(download.mimetype, "application/pdf")
        self.assertTrue(download.data.startswith(b"%PDF"))

    def test_workflow_skips_knowledge_without_attachment(self):
        with patch.object(
            AgentSupervisor, "run", return_value=fake_result()
        ):
            response = self._workflow()

        self.assertEqual(response.status_code, 201)
        data = response.get_json()
        self.assertEqual(data["knowledge_comparison"], "skipped")
        self.assertIn("Knowledge comparison skipped", data["answer"])
        self.assertIn("no knowledge base was attached", data["answer"])

    def test_workflow_rejects_foreign_knowledge_base(self):
        foreign = KnowledgeBase(user_id=self.other.id, name="Bob docs")
        db.session.add(foreign)
        db.session.commit()

        response = self._workflow(knowledge_base_id=foreign.id)
        self.assertEqual(response.status_code, 404)

    def test_workflow_validation(self):
        response = self.client.post(
            "/api/agents/workflow", headers=self.headers, json={}
        )
        self.assertEqual(response.status_code, 400)

        response = self._workflow(knowledge_base_id="nope")
        self.assertEqual(response.status_code, 400)

        other_conversation = Conversation(
            user_id=self.other.id, title="Other"
        )
        db.session.add(other_conversation)
        db.session.commit()
        response = self._workflow(conversation_id=other_conversation.id)
        self.assertEqual(response.status_code, 404)

    def test_workflow_supervisor_failure(self):
        with patch.object(
            AgentSupervisor,
            "run",
            return_value=fake_result(answer="", success=False),
        ):
            response = self._workflow()

        self.assertEqual(response.status_code, 502)
        self.assertFalse(response.get_json()["success"])
        self.assertEqual(GeneratedReport.query.count(), 0)

    def test_workflow_pdf_failure_keeps_findings(self):
        with patch.object(
            AgentSupervisor, "run", return_value=fake_result()
        ), patch(
            "app.routes.agent_routes.PdfGenerationService.render",
            side_effect=PdfGenerationError("The PDF report could not be generated."),
        ):
            response = self._workflow()

        self.assertEqual(response.status_code, 502)
        data = response.get_json()
        self.assertFalse(data["success"])
        self.assertIn("Sales grew", data["answer"])
        self.assertEqual(GeneratedReport.query.count(), 0)

    def test_report_download_is_owner_scoped(self):
        foreign_report = GeneratedReport(
            user_id=self.other.id,
            title="Foreign",
            report_type="multi_agent",
            document_ids=[],
            analysis_ids=[],
            file_name="foreign.pdf",
            file_path=os.path.join(self.temp_dir.name, "foreign.pdf"),
            status="completed",
        )
        db.session.add(foreign_report)
        db.session.commit()

        response = self.client.get(
            f"/api/agents/reports/{foreign_report.id}", headers=self.headers
        )
        self.assertEqual(response.status_code, 404)

        self.assertEqual(
            self.client.get(f"/api/agents/reports/{foreign_report.id}")
            .status_code,
            401,
        )


if __name__ == "__main__":
    unittest.main()
