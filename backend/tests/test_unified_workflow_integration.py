import os
import sys
import tempfile
import unittest
import uuid
from unittest.mock import patch

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from config import Config  # noqa: E402

Config.SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
Config.JWT_SECRET_KEY = "test-jwt-secret-key-for-unit-tests"
Config.SECRET_KEY = "test-secret-key"

from app import create_app  # noqa: E402
from app.agents.multi_agent.agent_artifacts import (  # noqa: E402
    artifact_kind_for,
    build_artifact,
    handoff_targets_for,
)
from app.agents.multi_agent.agent_config import AgentConfig  # noqa: E402
from app.agents.multi_agent.agent_context import AgentContext  # noqa: E402
from app.agents.multi_agent.agent_registry import AgentRegistry  # noqa: E402
from app.agents.multi_agent.agent_result import AgentResult  # noqa: E402
from app.agents.multi_agent.agent_supervisor import (  # noqa: E402
    AgentSupervisor,
)
from app.agents.multi_agent.base_agent import BaseAgent  # noqa: E402
from app.models import (  # noqa: E402
    AgentResultRecord,
    AgentRun,
    AgentRunTask,
    Conversation,
    GeneratedReport,
    User,
)
from app.orchestration.domain_classifier import DomainClassifier  # noqa: E402
from app.orchestration.execution_plan_builder import (  # noqa: E402
    ExecutionPlanBuilder,
)
from app.orchestration.unified_workflow_service import (  # noqa: E402
    UnifiedWorkflowService,
)
from app.services.agent_run_store import (  # noqa: E402
    AgentRunControl,
    AgentRunStore,
)
from app.services.workflow_monitor import WorkflowLiveMonitor  # noqa: E402
from extensions import db  # noqa: E402
from flask_jwt_extended import create_access_token  # noqa: E402


class RecordingAgent(BaseAgent):
    def __init__(self, name, *, capabilities=(), answer=None, data=None,
                 fail_times=0):
        super().__init__(
            AgentConfig(
                name=name,
                capabilities=list(capabilities or [name]),
            )
        )
        self.answer = answer or f"{name} answer"
        self.extra_data = dict(data or {})
        self.fail_times = fail_times
        self.calls = []

    def handle(self, context):
        self.calls.append({
            "message": context.message,
            "metadata": dict(context.metadata or {}),
        })
        if self.fail_times > 0:
            self.fail_times -= 1
            raise RuntimeError("temporary failure")
        return AgentResult(
            agent=self.name,
            success=True,
            answer=self.answer,
            data=dict(self.extra_data),
        )


def supervisor_with(agents, **kwargs):
    registry = AgentRegistry()
    for agent in agents:
        registry.register(agent)
    kwargs.setdefault("max_agent_retries", 0)
    kwargs.setdefault("correction_rounds", 0)
    return AgentSupervisor(registry=registry, **kwargs)


def workflow_context(plan, message="Analyze sales.xlsx and research the market"):
    classification = DomainClassifier.classify(message)
    metadata = {
        "workflow_plan": plan,
        "classification": classification.to_dict(),
        "unified_workflow": True,
    }
    return AgentContext(
        user_id=7,
        message=message,
        metadata=metadata,
    )


class ArtifactTests(unittest.TestCase):
    def test_artifact_kinds_and_targets(self):
        self.assertEqual(
            artifact_kind_for("data", {"file_name": "sales.xlsx"}),
            "tabular_analysis",
        )
        self.assertEqual(
            artifact_kind_for("knowledge", {}), "knowledge_findings"
        )
        self.assertEqual(
            artifact_kind_for("research", {}), "research_findings"
        )
        self.assertEqual(artifact_kind_for("document", {}), "document_analysis")
        self.assertEqual(artifact_kind_for("planning", {}), "workflow_plan")
        self.assertIn("research", handoff_targets_for("tabular_analysis"))
        self.assertIn("document", handoff_targets_for("tabular_analysis"))
        self.assertIn("research", handoff_targets_for("knowledge_findings"))
        self.assertIn("document", handoff_targets_for("research_findings"))

    def test_build_artifact_is_bounded_and_skips_failed(self):
        result = AgentResult(
            agent="data",
            success=True,
            answer="Sales grew 12%.",
            data={
                "file_name": "sales.xlsx",
                "format": "xlsx",
                "row_count": 120,
                "column_count": 4,
                "columns": [f"col_{index}" for index in range(50)],
                "charts": [{"title": "chart"}],
                "provider": "local",
                "model": "gemma",
                "api_key": "should-not-leak",
            },
            tools_used=["data_analysis"],
        )
        artifact = build_artifact(
            user_id=7,
            task_id="task_12345678",
            step_id="step_1",
            agent="data",
            result=result,
        )
        self.assertEqual(artifact["kind"], "tabular_analysis")
        self.assertEqual(artifact["owner_user_id"], 7)
        self.assertEqual(artifact["row_count"], 120)
        self.assertEqual(len(artifact["columns"]), 30)
        self.assertEqual(artifact["chart_count"], 1)
        self.assertNotIn("api_key", artifact)
        self.assertLessEqual(len(artifact["summary"]), 500)

        failed = AgentResult.failure("data", "boom")
        self.assertIsNone(
            build_artifact(
                user_id=7,
                task_id="task_12345678",
                step_id="step_1",
                agent="data",
                result=failed,
            )
        )


class UnifiedPlanIntegrationTests(unittest.TestCase):
    def test_builder_adds_handoff_dependencies_and_approvals(self):
        message = (
            "Analyze this uploaded Excel sales file, research the market "
            "and download a PDF report."
        )
        classification = DomainClassifier.classify(message)
        plan = ExecutionPlanBuilder.build(message, classification)
        payload = plan.to_dict()

        agents = [step["agent"] for step in payload["steps"]]
        self.assertIn("data", agents)
        self.assertIn("research", agents)
        self.assertLess(agents.index("data"), agents.index("research"))
        data_step = next(
            step for step in payload["steps"] if step["agent"] == "data"
        )
        research_step = next(
            step for step in payload["steps"] if step["agent"] == "research"
        )
        self.assertIn(data_step["step_id"], research_step["depends_on"])
        self.assertIn("data", research_step["handoff_from"])
        self.assertTrue(payload["approval_required"])
        self.assertTrue(data_step["requires_approval"])
        self.assertTrue(payload["approval_steps"])

    def test_service_build_context_metadata_includes_plan(self):
        service = UnifiedWorkflowService()
        metadata = service.build_context_metadata(
            "Analyze sales.xlsx and research the market."
        )
        self.assertTrue(metadata["unified_workflow"])
        self.assertIn("workflow_plan", metadata)
        self.assertIn("classification", metadata)
        self.assertEqual(
            metadata["workflow_plan"]["execution_endpoint"],
            "/api/agents/chat",
        )

    def test_supervisor_uses_unified_plan_and_emits_approval(self):
        message = (
            "Analyze this uploaded Excel sales file, research the market "
            "and download a PDF report."
        )
        classification = DomainClassifier.classify(message)
        plan = ExecutionPlanBuilder.build(
            message, classification
        ).to_dict()
        data_agent = RecordingAgent(
            "data",
            data={"file_name": "sales.xlsx", "row_count": 10},
        )
        research_agent = RecordingAgent("research")
        document_agent = RecordingAgent("document")
        supervisor = supervisor_with(
            [data_agent, research_agent, document_agent]
        )
        context = workflow_context(plan, message=message)
        events = []
        result = supervisor.run(
            context,
            task_id="task_unified_1",
            emit=lambda name, payload: events.append((name, payload)),
        )

        self.assertTrue(result.success)
        steps = result.data["steps"]
        self.assertEqual(
            [step["step_id"] for step in steps][:2], ["step_1", "step_2"]
        )
        research_step = next(
            step for step in steps if step["agent"] == "research"
        )
        self.assertIn("step_1", research_step["depends_on"])
        # Data artifact is handed to research as structured evidence.
        self.assertEqual(len(data_agent.calls), 1)
        self.assertIn("Excel", data_agent.calls[0]["message"])
        self.assertTrue(research_agent.calls)
        self.assertIn("tabular_analysis", research_agent.calls[0]["message"])
        self.assertIn("sales.xlsx", research_agent.calls[0]["message"])

        artifacts = result.data["artifacts"]
        self.assertEqual(artifacts[0]["kind"], "tabular_analysis")
        self.assertEqual(artifacts[0]["source_agent"], "data")
        self.assertEqual(artifacts[0]["owner_user_id"], 7)
        handoffs = result.data["artifact_handoffs"]
        self.assertTrue(
            any(
                item["source_agent"] == "data"
                and item["target_agent"] == "research"
                for item in handoffs
            )
        )
        workflow_state = result.data["workflow_state"]
        self.assertEqual(workflow_state["total_steps"], len(steps))
        self.assertIn("step_1", workflow_state["dependencies"])
        self.assertTrue(workflow_state["artifact_handoffs"])
        self.assertIn(
            "artifact_published",
            [name for name, _ in events],
        )
        self.assertIn(
            "artifact_handoff",
            [name for name, _ in events],
        )
        self.assertIn(
            "workflow_approval_required",
            [name for name, _ in events],
        )
        decisions = result.data["coordination"]["decisions"]
        self.assertTrue(
            any(item["action"] == "approval_required" for item in decisions)
        )

    def test_knowledge_findings_hand_off_to_research_and_document(self):
        plan = {
            "steps": [
                {"step_id": "step_1", "agent": "knowledge", "task": "Retrieve facts"},
                {
                    "step_id": "step_2",
                    "agent": "research",
                    "task": "Verify facts",
                    "depends_on": ["step_1"],
                },
                {
                    "step_id": "step_3",
                    "agent": "document",
                    "task": "Summarize documents",
                    "depends_on": ["step_1", "step_2"],
                    "allow_failed_dependencies": True,
                },
            ]
        }
        knowledge = RecordingAgent(
            "knowledge",
            data={
                "provider": "local",
                "model": "gemma",
                "sources": [{"title": "KB doc"}],
            },
        )
        research = RecordingAgent("research")
        document = RecordingAgent("document")
        supervisor = supervisor_with([knowledge, research, document])
        result = supervisor.run(workflow_context(plan), task_id="task_kb_1")

        self.assertTrue(result.success)
        self.assertTrue(research.calls)
        self.assertIn("knowledge_findings", research.calls[0]["message"])
        self.assertTrue(document.calls)
        self.assertIn("research_findings", document.calls[0]["message"])
        kinds = {item["kind"] for item in result.data["artifacts"]}
        self.assertIn("knowledge_findings", kinds)
        self.assertIn("research_findings", kinds)

    def test_plans_cover_every_supported_domain(self):
        from app.agents.multi_agent import build_default_registry

        registry = build_default_registry()
        cases = (
            ("Analyze this Excel sales file.", "data"),
            ("Research the latest market news.", "research"),
            ("Summarize this uploaded PDF document.", "document"),
            ("Search my knowledge base for related entities.", "knowledge"),
            ("Fix this Python bug in my code.", "coding"),
            ("Browse this website and summarize the page.", "browser"),
            ("Remember what we discussed earlier.", "memory"),
        )
        service = UnifiedWorkflowService()
        for message, expected_agent in cases:
            preview = service.preview(message)
            agents = [step["agent"] for step in preview["plan"]["steps"]]
            self.assertIn(expected_agent, agents, message)
            for agent in agents:
                self.assertIn(agent, registry, message)

        sensitive_browser = service.preview(
            "Browse this website and click the download button."
        )
        browser_step = next(
            step
            for step in sensitive_browser["plan"]["steps"]
            if step["agent"] == "browser"
        )
        self.assertTrue(sensitive_browser["plan"]["requires_approval"])
        self.assertTrue(browser_step["requires_approval"])

        sensitive_coding = service.preview(
            "Run this Python code and fix the bug."
        )
        coding_step = next(
            step
            for step in sensitive_coding["plan"]["steps"]
            if step["agent"] == "coding"
        )
        self.assertTrue(sensitive_coding["plan"]["requires_approval"])
        self.assertTrue(coding_step["requires_approval"])

    def test_workflow_state_tracks_failed_dependencies(self):
        plan = {
            "steps": [
                {"step_id": "step_1", "agent": "data", "task": "Analyze"},
                {
                    "step_id": "step_2",
                    "agent": "research",
                    "task": "Research",
                    "depends_on": ["step_1"],
                },
            ]
        }
        data_agent = RecordingAgent("data", fail_times=1)
        research_agent = RecordingAgent("research")
        supervisor = supervisor_with([data_agent, research_agent])
        result = supervisor.run(workflow_context(plan), task_id="task_fail_1")

        self.assertFalse(result.success)
        state = result.data["workflow_state"]
        self.assertEqual(state["status"], "failed")
        self.assertEqual(state["failed"], 1)
        self.assertEqual(state["skipped"], 1)
        self.assertEqual(state["completed"], 0)
        step_states = {item["step_id"]: item for item in state["steps"]}
        self.assertEqual(step_states["step_2"]["status"], "skipped")
        self.assertEqual(research_agent.calls, [])
        self.assertEqual(
            result.data["workflow_plan"]["steps"][0]["agent"], "data"
        )

    def test_retry_recovery_is_recorded_in_workflow_state(self):
        plan = {
            "steps": [
                {"step_id": "step_1", "agent": "data", "task": "Analyze"},
            ]
        }
        data_agent = RecordingAgent("data", fail_times=1)
        supervisor = supervisor_with(
            [data_agent], max_agent_retries=1
        )
        result = supervisor.run(
            workflow_context(plan), task_id="task_retry_1"
        )

        self.assertTrue(result.success)
        step = result.data["steps"][0]
        self.assertEqual(step["attempts"], 2)
        state = result.data["workflow_state"]
        self.assertEqual(state["status"], "completed")
        self.assertEqual(state["progress"], 100)
        recovery = state["recovery_decisions"]
        self.assertTrue(any(item["action"] == "retry" for item in recovery))


class WorkflowPersistenceTests(unittest.TestCase):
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
        AgentRunControl.reset()
        WorkflowLiveMonitor.reset()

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
        db.session.add(self.conversation)
        db.session.commit()

    def tearDown(self):
        WorkflowLiveMonitor.reset()
        AgentRunControl.reset()
        db.session.remove()
        db.drop_all()
        self.ctx.pop()

    def test_record_turn_persists_workflow_state_artifacts_and_handoffs(self):
        run = AgentRunStore.create_run(
            user_id=self.user.id,
            conversation_id=self.conversation.id,
            task_id="task_persist_1",
            message="Analyze and research",
            requested_model="auto",
            plan={"unified_plan": {"steps": []}},
        )
        result = AgentResult(
            agent="supervisor",
            success=True,
            answer="Combined.",
            data={
                "agent_plan": ["data", "research"],
                "steps": [
                    {
                        "step_id": "step_1",
                        "agent": "data",
                        "task": "Analyze",
                        "status": "completed",
                        "attempts": 1,
                        "duration_ms": 10,
                        "requires_approval": True,
                        "artifact_inputs": [],
                        "artifact_outputs": ["artifact:task_persist_1:step_1:data"],
                    },
                    {
                        "step_id": "step_2",
                        "agent": "research",
                        "task": "Research",
                        "status": "completed",
                        "attempts": 1,
                        "duration_ms": 12,
                        "depends_on": ["step_1"],
                        "artifact_inputs": ["artifact:task_persist_1:step_1:data"],
                    },
                ],
                "verification": {"completeness": "complete"},
                "aggregation": {"conflicts": []},
                "artifacts": [
                    {
                        "artifact_id": "artifact:task_persist_1:step_1:data",
                        "kind": "tabular_analysis",
                        "source_agent": "data",
                        "source_step_id": "step_1",
                        "owner_user_id": self.user.id,
                    }
                ],
                "artifact_handoffs": [
                    {
                        "artifact_id": "artifact:task_persist_1:step_1:data",
                        "source_agent": "data",
                        "target_agent": "research",
                        "target_step_id": "step_2",
                    }
                ],
                "workflow_state": {
                    "status": "completed",
                    "total_steps": 2,
                    "completed": 2,
                    "progress": 100,
                },
                "coordination": {"decisions": [{"action": "plan"}]},
                "approval_requirements": [
                    {"step_id": "step_1", "agent": "data"}
                ],
            },
        )

        AgentRunStore.record_turn(run, result)
        db.session.refresh(run)

        self.assertEqual(run.status, "completed")
        self.assertEqual(
            run.result["workflow_state"]["progress"], 100
        )
        self.assertEqual(
            run.result["artifacts"][0]["artifact_id"],
            "artifact:task_persist_1:step_1:data",
        )
        self.assertEqual(
            run.result["artifact_handoffs"][0]["target_agent"],
            "research",
        )
        self.assertEqual(
            run.result["coordination"]["decisions"][0]["action"], "plan"
        )

        tasks = (
            AgentRunTask.query.filter_by(run_id=run.id)
            .order_by(AgentRunTask.id.asc())
            .all()
        )
        self.assertEqual(len(tasks), 2)
        first_context = tasks[0].execution_context
        self.assertTrue(first_context["requires_approval"])
        self.assertEqual(
            first_context["artifact_outputs"],
            ["artifact:task_persist_1:step_1:data"],
        )
        second_context = tasks[1].execution_context
        self.assertEqual(
            second_context["dependency_results"][0]["artifact_ids"],
            ["artifact:task_persist_1:step_1:data"],
        )
        self.assertEqual(
            second_context["artifact_inputs"],
            ["artifact:task_persist_1:step_1:data"],
        )


class UnifiedWorkflowApiTests(unittest.TestCase):
    def setUp(self):
        self.report_dir = tempfile.TemporaryDirectory()
        self.app = create_app()
        self.app.config.update(
            TESTING=True,
            SQLALCHEMY_DATABASE_URI="sqlite:///:memory:",
            JWT_SECRET_KEY="test-jwt-secret-key-for-unit-tests",
            SECRET_KEY="test-secret-key",
            REPORT_FOLDER=self.report_dir.name,
        )
        self.ctx = self.app.app_context()
        self.ctx.push()
        db.drop_all()
        db.create_all()
        AgentRunControl.reset()
        WorkflowLiveMonitor.reset()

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
        db.session.add(self.conversation)
        db.session.commit()

        self.client = self.app.test_client()
        self.headers = {
            "Authorization": (
                "Bearer " + create_access_token(identity=str(self.user.id))
            )
        }
        self.other_headers = {
            "Authorization": (
                "Bearer " + create_access_token(identity=str(self.other.id))
            )
        }

    def tearDown(self):
        WorkflowLiveMonitor.reset()
        AgentRunControl.reset()
        db.session.remove()
        db.drop_all()
        self.ctx.pop()
        self.report_dir.cleanup()

    def _result(self, task_id, **overrides):
        data = {
            "agent_plan": ["data", "research"],
            "steps": [
                {
                    "step_id": "step_1",
                    "agent": "data",
                    "task": "Analyze",
                    "status": "completed",
                    "attempts": 1,
                    "duration_ms": 10,
                    "requires_approval": True,
                    "depends_on": [],
                    "artifact_inputs": [],
                    "artifact_outputs": [
                        f"artifact:{task_id}:step_1:data"
                    ],
                },
                {
                    "step_id": "step_2",
                    "agent": "research",
                    "task": "Research",
                    "status": "completed",
                    "attempts": 1,
                    "duration_ms": 12,
                    "depends_on": ["step_1"],
                    "artifact_inputs": [
                        f"artifact:{task_id}:step_1:data"
                    ],
                },
            ],
            "verification": {"completeness": "complete"},
            "completeness": "complete",
            "aggregation": {"conflicts": [], "citation_issues": []},
            "sources": [],
            "task_id": task_id,
            "artifacts": [
                {
                    "artifact_id": f"artifact:{task_id}:step_1:data",
                    "kind": "tabular_analysis",
                    "source_agent": "data",
                    "source_step_id": "step_1",
                    "owner_user_id": self.user.id,
                    "summary": "Sales grew.",
                }
            ],
            "artifact_handoffs": [
                {
                    "artifact_id": f"artifact:{task_id}:step_1:data",
                    "kind": "tabular_analysis",
                    "source_agent": "data",
                    "source_step_id": "step_1",
                    "target_agent": "research",
                    "target_step_id": "step_2",
                }
            ],
            "workflow_state": {
                "status": "completed",
                "total_steps": 2,
                "completed": 2,
                "failed": 0,
                "progress": 100,
                "steps": [],
                "dependencies": {"step_1": [], "step_2": ["step_1"]},
                "artifacts": [
                    {
                        "artifact_id": f"artifact:{task_id}:step_1:data",
                        "kind": "tabular_analysis",
                        "source_agent": "data",
                        "source_step_id": "step_1",
                        "owner_user_id": self.user.id,
                    }
                ],
                "artifact_handoffs": [],
                "conflicts": [],
                "verification_requests": [],
                "recovery_decisions": [
                    {"action": "retry", "agent": "data"}
                ],
            },
            "coordination": {
                "decisions": [{"action": "retry", "agent": "data"}],
                "conflicts": [],
                "timeline": [],
            },
            "shared_state": {"keys": ["artifacts"], "findings": 2},
            "approval_requirements": [
                {"step_id": "step_1", "agent": "data"}
            ],
        }
        data.update(overrides)
        return AgentResult(
            agent="supervisor",
            success=True,
            answer="Unified workflow answer.",
            data=data,
            children=[
                AgentResult(
                    agent="data",
                    success=True,
                    answer="Sales grew.",
                    data={"file_name": "sales.xlsx"},
                ),
                AgentResult(
                    agent="research",
                    success=True,
                    answer="Market grew.",
                ),
            ],
            duration_ms=30,
        )

    def test_chat_uses_unified_plan_and_returns_workflow_fields(self):
        captured = {}

        def fake_run(supervisor_self, context, **kwargs):
            captured["metadata"] = dict(context.metadata or {})
            captured["emit"] = kwargs.get("emit")
            if kwargs.get("emit"):
                kwargs["emit"](
                    "multi_agent_plan",
                    {
                        "round": 1,
                        "steps": [
                            {
                                "step_id": "step_1",
                                "agent": "data",
                                "task": "Analyze",
                                "status": "pending",
                                "depends_on": [],
                            }
                        ],
                    },
                )
                kwargs["emit"](
                    "agent_started",
                    {
                        "agent": "data",
                        "step_id": "step_1",
                        "task": "Analyze",
                        "requires_approval": True,
                    },
                )
                kwargs["emit"](
                    "agent_completed",
                    {
                        "agent": "data",
                        "step_id": "step_1",
                        "success": True,
                        "duration_ms": 10,
                        "attempts": 1,
                    },
                )
                kwargs["emit"](
                    "artifact_published",
                    {
                        "artifact_id": "artifact:task:step_1:data",
                        "kind": "tabular_analysis",
                        "source_agent": "data",
                        "step_id": "step_1",
                        "owner_user_id": 1,
                    },
                )
            return self._result(kwargs["task_id"])

        task_id = "task_" + uuid.uuid4().hex[:12]
        with patch.object(AgentSupervisor, "run", new=fake_run):
            response = self.client.post(
                "/api/agents/chat",
                headers=self.headers,
                json={
                    "conversation_id": self.conversation.id,
                    "message": (
                        "Analyze this uploaded Excel sales file, research "
                        "the market and download a PDF report."
                    ),
                    "task_id": task_id,
                },
            )

        self.assertEqual(response.status_code, 200, response.get_json())
        data = response.get_json()
        self.assertTrue(data["success"])
        self.assertIn("workflow_plan", captured["metadata"])
        self.assertIn("classification", captured["metadata"])
        self.assertEqual(
            data["plan"]["execution_endpoint"], "/api/agents/chat"
        )
        self.assertEqual(data["classification"]["task_kind"], "analysis")
        self.assertEqual(data["artifacts"][0]["kind"], "tabular_analysis")
        self.assertTrue(data["artifact_handoffs"])
        self.assertEqual(
            data["workflow_state"]["progress"], 100
        )
        self.assertEqual(data["approval_requirements"][0]["agent"], "data")
        self.assertEqual(
            data["coordination"]["decisions"][0]["action"], "retry"
        )

        live = self.client.get(
            f"/api/tasks/workflows/{task_id}", headers=self.headers
        )
        self.assertEqual(live.status_code, 200)
        live_data = live.get_json()
        self.assertTrue(live_data["live"])
        workflow = live_data["workflow"]
        self.assertEqual(workflow["status"], "completed")
        self.assertTrue(
            any(
                event["event"] == "agent_started"
                for event in workflow["events"]
            )
        )
        self.assertTrue(workflow["artifacts"])

        other = self.client.get(
            f"/api/tasks/workflows/{task_id}", headers=self.other_headers
        )
        self.assertEqual(other.status_code, 404)

    def test_workflow_status_falls_back_to_persisted_run(self):
        result = self._result("task_persisted_1")
        run = AgentRunStore.create_run(
            user_id=self.user.id,
            conversation_id=self.conversation.id,
            task_id="task_persisted_1",
            message="Analyze and research",
            requested_model="auto",
            plan={
                "unified_plan": {"steps": [{"agent": "data"}]},
                "classification": {"task_kind": "report"},
            },
        )
        AgentRunStore.record_turn(run, result)
        WorkflowLiveMonitor.reset()

        response = self.client.get(
            "/api/tasks/workflows/task_persisted_1",
            headers=self.headers,
        )
        self.assertEqual(response.status_code, 200)
        data = response.get_json()
        self.assertFalse(data["live"])
        workflow = data["workflow"]
        self.assertEqual(workflow["run_id"], run.id)
        self.assertEqual(workflow["status"], "completed")
        self.assertEqual(workflow["artifacts"][0]["kind"], "tabular_analysis")
        self.assertEqual(workflow["workflow_state"]["progress"], 100)
        self.assertIn("unified_plan", workflow["plan"])

        other = self.client.get(
            "/api/tasks/workflows/task_persisted_1",
            headers=self.other_headers,
        )
        self.assertEqual(other.status_code, 404)

        listed = self.client.get(
            "/api/tasks/workflows", headers=self.headers
        )
        self.assertEqual(listed.status_code, 200)
        self.assertEqual(listed.get_json()["count"], 1)
        other_list = self.client.get(
            "/api/tasks/workflows", headers=self.other_headers
        )
        self.assertEqual(other_list.get_json()["count"], 0)

    def test_workflow_status_validates_task_id(self):
        response = self.client.get(
            "/api/tasks/workflows/bad id!", headers=self.headers
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(
            self.client.get("/api/tasks/workflows/task_12345678").status_code,
            401,
        )

    def test_workflow_report_endpoint_returns_artifacts_and_handoffs(self):
        task_id = "task_report_1"
        with patch.object(
            AgentSupervisor, "run", return_value=self._result(task_id)
        ):
            response = self.client.post(
                "/api/agents/workflow",
                headers=self.headers,
                json={
                    "conversation_id": self.conversation.id,
                    "message": "Analyze and research and report.",
                    "task_id": task_id,
                },
            )

        self.assertEqual(response.status_code, 201, response.get_json())
        data = response.get_json()
        self.assertTrue(data["success"])
        self.assertTrue(data["report"]["download_url"])
        self.assertEqual(data["artifacts"][0]["kind"], "tabular_analysis")
        self.assertTrue(data["artifact_handoffs"])
        self.assertEqual(data["workflow_state"]["progress"], 100)
        self.assertIn("plan", data)
        self.assertEqual(GeneratedReport.query.count(), 1)
        run = AgentRun.query.filter_by(task_id=task_id).first()
        self.assertIsNotNone(run)
        self.assertEqual(run.result["workflow_state"]["progress"], 100)

    def test_resume_restores_artifacts_ownership_and_updates_state(self):
        task_id = "task_resume_1"
        artifact_id = f"artifact:{task_id}:step_1:data"
        run = AgentRunStore.create_run(
            user_id=self.user.id,
            conversation_id=self.conversation.id,
            task_id=task_id,
            message="Analyze and research",
            requested_model="auto",
            plan={"unified_plan": {"steps": []}},
        )
        run.status = "interrupted"
        first = AgentRunTask(
            run_id=run.id,
            user_id=self.user.id,
            step_id="step_1",
            agent_name="data",
            task="Analyze",
            status="completed",
            attempts=1,
            duration_ms=10,
            execution_context={
                "input_payload": {"message": "Analyze and research"},
                "execution_status": "completed",
                "artifact_outputs": [artifact_id],
            },
        )
        second = AgentRunTask(
            run_id=run.id,
            user_id=self.user.id,
            step_id="step_2",
            agent_name="research",
            task="Research",
            status="failed",
            attempts=1,
            duration_ms=5,
            error="The agent failed.",
            execution_context={
                "input_payload": {"message": "Analyze and research"},
                "execution_status": "failed",
                "dependency_results": [
                    {
                        "step_id": "step_1",
                        "agent": "data",
                        "status": "completed",
                        "artifact_ids": [artifact_id],
                    }
                ],
                "artifact_inputs": [artifact_id],
            },
        )
        db.session.add_all([first, second])
        db.session.flush()
        db.session.add(AgentResultRecord(
            run_id=run.id,
            task_id=first.id,
            user_id=self.user.id,
            agent_name="data",
            success=True,
            answer="Sales grew 12%.",
            data={"file_name": "sales.xlsx"},
        ))
        run.result = {
            "answer": "Partial answer.",
            "completeness": "partial",
            "artifacts": [
                {
                    "artifact_id": artifact_id,
                    "kind": "tabular_analysis",
                    "source_agent": "data",
                    "source_step_id": "step_1",
                    "owner_user_id": self.user.id,
                    "summary": "Sales grew 12%.",
                    "file_name": "sales.xlsx",
                    "row_count": 120,
                }
            ],
            "artifact_handoffs": [],
            "workflow_state": {
                "status": "partial",
                "total_steps": 2,
                "completed": 1,
                "failed": 1,
                "progress": 50,
                "steps": [],
                "artifacts": [],
                "artifact_handoffs": [],
            },
        }
        db.session.commit()

        captured = {}

        def fake_run(supervisor_self, context, **kwargs):
            captured["message"] = context.message
            captured["metadata"] = dict(context.metadata or {})
            captured["emit"] = kwargs.get("emit")
            return AgentResult(
                agent="supervisor",
                success=True,
                answer="Resumed research answer.",
                data={
                    "agent_plan": ["research"],
                    "steps": [
                        {
                            "step_id": "step_2",
                            "agent": "research",
                            "task": "Research",
                            "status": "completed",
                            "attempts": 1,
                            "duration_ms": 8,
                            "depends_on": ["step_1"],
                        }
                    ],
                    "verification": {"completeness": "complete"},
                    "aggregation": {"conflicts": []},
                    "artifacts": [
                        {
                            "artifact_id": (
                                f"artifact:{task_id}:step_2:research"
                            ),
                            "kind": "research_findings",
                            "source_agent": "research",
                            "source_step_id": "step_2",
                            "owner_user_id": self.user.id,
                            "summary": "Resumed research answer.",
                        }
                    ],
                    "artifact_handoffs": [],
                },
            )

        with patch.object(AgentSupervisor, "run", new=fake_run):
            response = self.client.post(
                f"/api/agents/runs/{run.id}/resume",
                headers=self.headers,
                json={"idempotency_key": "resume-key-1"},
            )

        self.assertEqual(response.status_code, 200, response.get_json())
        data = response.get_json()
        self.assertTrue(data["resumed"])
        self.assertIn(artifact_id, captured["message"])
        self.assertIn("sales.xlsx", captured["message"])
        self.assertIn("Sales grew 12%.", captured["message"])
        self.assertEqual(
            data["workflow_state"]["progress"], 100
        )
        self.assertEqual(data["workflow_state"]["status"], "completed")
        self.assertEqual(
            data["workflow_state"]["recovery_decisions"], []
        )
        artifact_ids = [item["artifact_id"] for item in data["artifacts"]]
        self.assertIn(artifact_id, artifact_ids)
        self.assertIn(
            f"artifact:{task_id}:step_2:research", artifact_ids
        )

        db.session.refresh(run)
        self.assertEqual(run.status, "completed")
        self.assertEqual(
            len(run.result["artifacts"]), 2
        )
        self.assertEqual(
            run.result["workflow_state"]["completed"], 2
        )
        self.assertEqual(run.result["workflow_state"]["failed"], 0)

        # Idempotent replay must not execute again.
        with patch.object(
            AgentSupervisor,
            "run",
            side_effect=AssertionError("should not re-run"),
        ):
            replay = self.client.post(
                f"/api/agents/runs/{run.id}/resume",
                headers=self.headers,
                json={"idempotency_key": "resume-key-1"},
            )
        self.assertEqual(replay.status_code, 200)
        self.assertTrue(replay.get_json()["idempotent_replay"])

    def test_resume_skips_foreign_artifacts(self):
        task_id = "task_resume_2"
        run = AgentRunStore.create_run(
            user_id=self.user.id,
            conversation_id=self.conversation.id,
            task_id=task_id,
            message="Research this",
            requested_model="auto",
            plan={},
        )
        run.status = "interrupted"
        task = AgentRunTask(
            run_id=run.id,
            user_id=self.user.id,
            step_id="step_1",
            agent_name="research",
            task="Research",
            status="failed",
            attempts=1,
            execution_context={
                "input_payload": {"message": "Research this"},
                "dependency_results": [
                    {"step_id": "step_0", "agent": "data"}
                ],
            },
        )
        db.session.add(task)
        run.result = {
            "artifacts": [
                {
                    "artifact_id": "artifact:foreign",
                    "source_agent": "data",
                    "source_step_id": "step_0",
                    "owner_user_id": self.other.id,
                    "summary": "Foreign secret.",
                }
            ]
        }
        db.session.commit()

        captured = {}

        def fake_run(supervisor_self, context, **kwargs):
            captured["message"] = context.message
            return AgentResult(
                agent="supervisor",
                success=True,
                answer="Resumed.",
                data={
                    "steps": [
                        {
                            "step_id": "step_1",
                            "agent": "research",
                            "status": "completed",
                            "attempts": 1,
                            "duration_ms": 1,
                        }
                    ],
                    "verification": {"completeness": "complete"},
                    "aggregation": {"conflicts": []},
                },
            )

        with patch.object(AgentSupervisor, "run", new=fake_run):
            response = self.client.post(
                f"/api/agents/runs/{run.id}/resume",
                headers=self.headers,
                json={},
            )
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("Foreign secret.", captured["message"])
        self.assertNotIn("artifact:foreign", captured["message"])


if __name__ == "__main__":
    unittest.main()
