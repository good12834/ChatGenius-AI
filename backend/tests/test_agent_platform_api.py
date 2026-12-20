import os
import sys
import tempfile
import unittest
import uuid
from datetime import datetime, timedelta, timezone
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
    AgentActionRecord,
    AgentExecutionRecord,
    AgentMessageRecord,
    AgentResultRecord,
    AgentRun,
    AgentRunTask,
    Conversation,
    GeneratedReport,
    Message,
    User,
)
from app.services.agent_run_store import (  # noqa: E402
    AgentRunControl,
    AgentRunStore,
)
from extensions import db  # noqa: E402
from flask_jwt_extended import create_access_token  # noqa: E402


def fake_supervisor_result(answer="Combined answer.", success=True):
    return AgentResult(
        agent="supervisor",
        success=success,
        answer=answer,
        data={
            "agent_plan": ["data"],
            "steps": [
                {
                    "step_id": "step_1",
                    "agent": "data",
                    "task": "calculate 6 * 7",
                    "status": "completed" if success else "failed",
                    "attempts": 2 if success else 1,
                    "duration_ms": 12,
                    "error": None if success else "The agent failed.",
                    "depends_on": [],
                }
            ],
            "verification": {
                "completeness": "complete" if success else "failed",
                "required_steps": 1,
                "completed_required": 1 if success else 0,
                "failed_required": [] if success else ["data"],
            },
            "sources": [{"title": "doc", "url": "https://example.com/doc"}],
            "aggregation": {
                "conflicts": [],
                "citation_issues": [],
                "schema_issues": [],
                "duplicates_removed": 0,
            },
        },
        children=[
            AgentResult(
                agent="data",
                success=success,
                answer="42" if success else "",
                error=None if success else "The agent failed.",
                tools_used=["calculator"],
                duration_ms=12,
            )
        ],
        duration_ms=25,
    )


class AgentPlatformTestCase(unittest.TestCase):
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
        AgentRunControl.reset()
        db.session.remove()
        db.drop_all()
        self.ctx.pop()
        self.report_dir.cleanup()

    def _run(self, **kwargs):
        defaults = dict(
            user_id=self.user.id,
            conversation_id=self.conversation.id,
            task_id="task_test",
            message="do the work",
            requested_model="auto",
        )
        defaults.update(kwargs)
        return AgentRunStore.create_run(**defaults)


class ModelAndStoreTests(AgentPlatformTestCase):
    def test_run_children_and_cascade(self):
        run = self._run()
        task = AgentRunTask(
            run_id=run.id,
            user_id=self.user.id,
            step_id="step_1",
            agent_name="data",
            status="completed",
        )
        db.session.add(task)
        db.session.flush()
        db.session.add(AgentResultRecord(
            run_id=run.id,
            task_id=task.id,
            user_id=self.user.id,
            agent_name="data",
            success=True,
            answer="42",
        ))
        db.session.add(AgentExecutionRecord(
            run_id=run.id,
            task_id=task.id,
            user_id=self.user.id,
            agent_name="data",
            status="completed",
        ))
        db.session.add(AgentMessageRecord(
            task_id=run.task_id,
            run_id=run.id,
            user_id=self.user.id,
            sender="dispatcher",
            recipient="data",
            message_type="task_assignment",
        ))
        db.session.commit()

        db.session.refresh(run)
        self.assertEqual(len(run.tasks), 1)
        self.assertEqual(len(run.results), 1)
        self.assertEqual(len(run.executions), 1)
        self.assertEqual(run.tasks[0].results[0].answer, "42")

        detail = run.to_dict(include_details=True)
        self.assertEqual(detail["tasks"][0]["agent_name"], "data")
        self.assertEqual(detail["results"][0]["answer"], "42")

        db.session.delete(run)
        db.session.commit()
        self.assertEqual(AgentRunTask.query.count(), 0)
        self.assertEqual(AgentResultRecord.query.count(), 0)
        self.assertEqual(AgentExecutionRecord.query.count(), 0)
        # Messages outlive the run (FK is ON DELETE SET NULL; SQLite does not
        # enforce it in this test setup, so only survival is asserted).
        message = AgentMessageRecord.query.first()
        self.assertIsNotNone(message)

    def test_record_turn_and_backfill(self):
        run = self._run()
        db.session.add(AgentMessageRecord(
            task_id=run.task_id,
            user_id=self.user.id,
            sender="dispatcher",
            recipient="data",
            message_type="task_assignment",
        ))
        db.session.commit()

        AgentRunStore.record_turn(run, fake_supervisor_result())

        db.session.refresh(run)
        self.assertEqual(run.status, "completed")
        self.assertEqual(run.agent_count, 1)
        self.assertEqual(run.completed_count, 1)
        self.assertEqual(run.failed_count, 0)
        self.assertEqual(run.result["answer"], "Combined answer.")
        self.assertEqual(run.result["agents"], ["data"])
        self.assertIsNotNone(run.completed_at)

        task = AgentRunTask.query.filter_by(run_id=run.id).first()
        self.assertEqual(task.agent_name, "data")
        self.assertEqual(task.attempts, 2)

        executions = AgentExecutionRecord.query.filter_by(
            run_id=run.id
        ).order_by(AgentExecutionRecord.attempt).all()
        self.assertEqual(len(executions), 2)
        self.assertEqual(executions[0].status, "failed")
        self.assertEqual(executions[1].status, "completed")

        message = AgentMessageRecord.query.first()
        self.assertEqual(message.run_id, run.id)

    def test_record_failed_turn(self):
        run = self._run()
        AgentRunStore.record_turn(run, fake_supervisor_result(success=False))
        db.session.refresh(run)
        self.assertEqual(run.status, "failed")
        self.assertEqual(run.failed_count, 1)
        self.assertEqual(run.completed_count, 0)

    def test_record_turn_marks_cancelled(self):
        run = self._run()
        AgentRunStore.record_turn(
            run, fake_supervisor_result(), cancelled=True
        )
        db.session.refresh(run)
        self.assertEqual(run.status, "cancelled")

    def test_prune_retention(self):
        run = self._run()
        run.created_at = datetime.now(timezone.utc) - timedelta(days=90)
        db.session.commit()

        deleted = AgentRunStore.prune(retention_days=30)
        self.assertEqual(deleted, 1)
        self.assertEqual(AgentRun.query.count(), 0)


class AgentApiTests(AgentPlatformTestCase):
    def test_list_agents(self):
        response = self.client.get("/api/agents", headers=self.headers)
        self.assertEqual(response.status_code, 200)
        data = response.get_json()
        self.assertEqual(data["count"], 8)
        research = next(
            item for item in data["agents"] if item["agent"] == "research"
        )
        self.assertIn("web_search", research["capabilities"])

        self.assertEqual(
            self.client.get("/api/agents").status_code, 401
        )

    def test_chat_endpoint(self):
        result = fake_supervisor_result()
        with patch.object(
            AgentSupervisor, "run", return_value=result
        ) as supervisor_run:
            response = self.client.post(
                "/api/agents/chat",
                headers=self.headers,
                json={
                    "conversation_id": self.conversation.id,
                    "message": "calculate 6 * 7",
                    "agents": ["data"],
                },
            )

        self.assertEqual(response.status_code, 200)
        data = response.get_json()
        self.assertTrue(data["success"])
        self.assertEqual(data["answer"], "Combined answer.")
        self.assertEqual(data["agents"], ["data"])
        self.assertEqual(data["completeness"], "complete")
        self.assertIsNotNone(data["run_id"])
        supervisor_run.assert_called_once()

        messages = Message.query.filter_by(
            conversation_id=self.conversation.id
        ).order_by(Message.id).all()
        self.assertEqual(
            [message.role for message in messages], ["user", "assistant"]
        )
        self.assertEqual(messages[1].content, "Combined answer.")

        run = AgentRun.query.get(data["run_id"])
        self.assertEqual(run.status, "completed")
        self.assertEqual(run.completed_count, 1)
        self.assertEqual(AgentRunTask.query.filter_by(run_id=run.id).count(), 1)

    def test_chat_validation(self):
        response = self.client.post(
            "/api/agents/chat", headers=self.headers, json={}
        )
        self.assertEqual(response.status_code, 400)

        response = self.client.post(
            "/api/agents/chat",
            headers=self.headers,
            json={
                "conversation_id": self.conversation.id,
                "message": "hi",
                "agents": ["does-not-exist"],
            },
        )
        self.assertEqual(response.status_code, 400)

        other_conversation = Conversation(
            user_id=self.other.id, title="Other"
        )
        db.session.add(other_conversation)
        db.session.commit()

        response = self.client.post(
            "/api/agents/chat",
            headers=self.headers,
            json={
                "conversation_id": other_conversation.id,
                "message": "hi",
            },
        )
        self.assertEqual(response.status_code, 404)

        self.assertEqual(
            self.client.post(
                "/api/agents/chat", json={"conversation_id": 1, "message": "x"}
            ).status_code,
            401,
        )

    def test_chat_failed_result(self):
        with patch.object(
            AgentSupervisor,
            "run",
            return_value=fake_supervisor_result(answer="", success=False),
        ):
            response = self.client.post(
                "/api/agents/chat",
                headers=self.headers,
                json={
                    "conversation_id": self.conversation.id,
                    "message": "do something hard",
                },
            )

        self.assertEqual(response.status_code, 502)
        data = response.get_json()
        self.assertFalse(data["success"])
        self.assertIsNotNone(data["run_id"])
        run = AgentRun.query.get(data["run_id"])
        self.assertEqual(run.status, "failed")

    def test_runs_list_detail_and_owner_isolation(self):
        own = self._run()
        foreign = AgentRunStore.create_run(
            user_id=self.other.id,
            conversation_id=None,
            task_id="task_other",
            message="other",
            requested_model="auto",
        )

        response = self.client.get(
            "/api/agents/runs", headers=self.headers
        )
        self.assertEqual(response.status_code, 200)
        ids = [run["id"] for run in response.get_json()["runs"]]
        self.assertEqual(ids, [own.id])

        response = self.client.get(
            f"/api/agents/runs/{own.id}?include_details=1",
            headers=self.headers,
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("tasks", response.get_json()["run"])

        response = self.client.get(
            f"/api/agents/runs/{foreign.id}", headers=self.headers
        )
        self.assertEqual(response.status_code, 404)

        response = self.client.get(
            f"/api/agents/runs/{own.id}/tasks", headers=self.headers
        )
        self.assertEqual(response.status_code, 200)

    def test_cancel_run(self):
        run = self._run()
        event = AgentRunControl.register(run.id)

        response = self.client.post(
            f"/api/agents/runs/{run.id}/cancel", headers=self.headers
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.get_json()["signalled"])
        self.assertTrue(event.is_set())

        db.session.refresh(run)
        self.assertIsNotNone(run.cancel_requested_at)

        AgentRunStore.record_turn(
            run, fake_supervisor_result(), cancelled=True
        )
        db.session.refresh(run)
        self.assertEqual(run.status, "cancelled")

        response = self.client.post(
            f"/api/agents/runs/{run.id}/cancel", headers=self.headers
        )
        self.assertEqual(response.status_code, 409)

        AgentRunControl.release(run.id)

    def test_retry_failed_task(self):
        run = self._run()
        task = AgentRunTask(
            run_id=run.id,
            user_id=self.user.id,
            step_id="step_1",
            agent_name="data",
            task="calculate 6 * 7",
            status="failed",
            error="boom",
        )
        db.session.add(task)
        db.session.commit()

        with patch.object(
            AgentSupervisor, "run", return_value=fake_supervisor_result()
        ):
            response = self.client.post(
                f"/api/agents/tasks/{task.id}/retry",
                headers=self.headers,
            )

        self.assertEqual(response.status_code, 200)
        data = response.get_json()
        self.assertTrue(data["success"])
        self.assertIsNotNone(data["run_id"])
        db.session.refresh(task)
        self.assertEqual(task.status, "retried")

        # Only failed tasks can be retried.
        response = self.client.post(
            f"/api/agents/tasks/{task.id}/retry", headers=self.headers
        )
        self.assertEqual(response.status_code, 409)

    def test_cancel_run_by_task(self):
        run = self._run(task_id="task_client_123")
        event = AgentRunControl.register(run.id)

        response = self.client.post(
            "/api/agents/runs/cancel",
            headers=self.headers,
            json={"task_id": "task_client_123"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.get_json()["signalled"])
        self.assertTrue(event.is_set())
        db.session.refresh(run)
        # The request is recorded, but the worker finalizes the status.
        self.assertEqual(run.status, "running")
        self.assertIsNotNone(run.cancel_requested_at)

        AgentRunStore.record_turn(
            run, fake_supervisor_result(), cancelled=True
        )
        db.session.refresh(run)
        self.assertEqual(run.status, "cancelled")

        # Idempotent second cancel.
        again = self.client.post(
            "/api/agents/runs/cancel",
            headers=self.headers,
            json={"task_id": "task_client_123"},
        )
        self.assertEqual(again.status_code, 200)
        self.assertTrue(again.get_json()["already_finished"])

        missing = self.client.post(
            "/api/agents/runs/cancel",
            headers=self.headers,
            json={"task_id": "task_missing_1"},
        )
        self.assertEqual(missing.status_code, 404)

        invalid = self.client.post(
            "/api/agents/runs/cancel",
            headers=self.headers,
            json={"task_id": "!!"},
        )
        self.assertEqual(invalid.status_code, 400)
        AgentRunControl.release(run.id)

    def test_chat_uses_client_task_id(self):
        with patch.object(
            AgentSupervisor, "run", return_value=fake_supervisor_result()
        ):
            response = self.client.post(
                "/api/agents/chat",
                headers=self.headers,
                json={
                    "conversation_id": self.conversation.id,
                    "message": "hello",
                    "task_id": "task_from_client_1",
                },
            )

        self.assertEqual(response.status_code, 200)
        run = db.session.get(AgentRun, response.get_json()["run_id"])
        self.assertEqual(run.task_id, "task_from_client_1")

        duplicate = self.client.post(
            "/api/agents/chat",
            headers=self.headers,
            json={
                "conversation_id": self.conversation.id,
                "message": "hello",
                "task_id": "task_from_client_1",
            },
        )
        self.assertEqual(duplicate.status_code, 409)

    def test_resume_run_and_idempotency(self):
        run = self._run()
        run.status = "partial"
        task = AgentRunTask(
            run_id=run.id,
            user_id=self.user.id,
            step_id="step_1",
            agent_name="data",
            task="calculate 6 * 7",
            status="failed",
            attempts=1,
            error="boom",
        )
        db.session.add(task)
        db.session.commit()

        with patch.object(
            AgentSupervisor, "run", return_value=fake_supervisor_result()
        ) as resumed:
            response = self.client.post(
                f"/api/agents/runs/{run.id}/resume",
                headers=self.headers,
                json={"idempotency_key": "resume-key-1"},
            )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.get_json()["resumed"])
        self.assertEqual(resumed.call_count, 1)

        db.session.refresh(task)
        self.assertEqual(task.status, "completed")
        db.session.refresh(run)
        self.assertEqual(run.status, "completed")
        self.assertIn("Combined answer.", run.result["answer"])

        with patch.object(AgentSupervisor, "run") as replay:
            response = self.client.post(
                f"/api/agents/runs/{run.id}/resume",
                headers=self.headers,
                json={"idempotency_key": "resume-key-1"},
            )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.get_json()["idempotent_replay"])
        replay.assert_not_called()

        response = self.client.post(
            f"/api/agents/runs/{run.id}/resume",
            headers=self.headers,
            json={"idempotency_key": "other-key"},
        )
        self.assertEqual(response.status_code, 409)

    def test_resume_is_owner_scoped(self):
        run = self._run()
        response = self.client.post(
            f"/api/agents/runs/{run.id}/resume",
            headers=self.other_headers,
        )
        self.assertEqual(response.status_code, 404)

    def test_pdf_fault_injection(self):
        self.app.config["ALLOW_FAULT_INJECTION"] = True
        with patch.object(
            AgentSupervisor, "run", return_value=fake_supervisor_result()
        ):
            response = self.client.post(
                "/api/agents/workflow",
                headers=self.headers,
                json={
                    "conversation_id": self.conversation.id,
                    "message": "summarize the findings",
                    "pdf_test_mode": "force_failure",
                },
            )

        self.assertEqual(response.status_code, 502)
        data = response.get_json()
        self.assertIn("Simulated PDF generation failure", data["message"])
        self.assertEqual(data["answer"], "Combined answer.")
        self.assertEqual(GeneratedReport.query.count(), 0)

        # The flag is ignored unless fault injection is enabled.
        self.app.config["ALLOW_FAULT_INJECTION"] = False
        with patch.object(
            AgentSupervisor, "run", return_value=fake_supervisor_result()
        ):
            response = self.client.post(
                "/api/agents/workflow",
                headers=self.headers,
                json={
                    "conversation_id": self.conversation.id,
                    "message": "summarize the findings",
                    "pdf_test_mode": "force_failure",
                },
            )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(GeneratedReport.query.count(), 1)

    def test_record_turn_stores_execution_context(self):
        run = self._run(
            plan={"knowledge_base_id": 5, "file_id": 9}
        )
        AgentRunStore.record_turn(run, fake_supervisor_result())

        task = AgentRunTask.query.filter_by(run_id=run.id).first()
        execution = task.execution_context

        self.assertEqual(execution["assigned_agent"], "data")
        self.assertEqual(execution["task_description"], "calculate 6 * 7")
        self.assertEqual(execution["knowledge_base_id"], 5)
        self.assertEqual(execution["uploaded_file_ids"], [9])
        self.assertEqual(execution["execution_status"], "completed")
        self.assertEqual(execution["retry_count"], 1)
        self.assertEqual(execution["tool_permissions"], ["calculator"])
        self.assertEqual(
            execution["input_payload"]["conversation_id"],
            self.conversation.id,
        )
        self.assertEqual(
            execution["dependency_results"], []
        )

    def test_mark_stale_runs(self):
        run = self._run()
        run.started_at = datetime.now(timezone.utc) - timedelta(hours=2)
        db.session.commit()

        count = AgentRunStore.mark_stale(600, user_id=self.user.id)
        self.assertEqual(count, 1)

        db.session.refresh(run)
        self.assertEqual(run.status, "interrupted")

        self.assertEqual(
            AgentRunStore.mark_stale(600, user_id=self.user.id), 0
        )

    def test_resume_restores_context_with_ownership_revalidation(self):
        from app.models import KnowledgeBase, UploadedFile

        owned_kb = KnowledgeBase(user_id=self.user.id, name="Owned")
        foreign_kb = KnowledgeBase(user_id=self.other.id, name="Foreign")
        db.session.add_all([owned_kb, foreign_kb])
        db.session.commit()

        owned_file = UploadedFile(
            user_id=self.user.id,
            original_filename="owned.csv",
            stored_filename="owned.csv",
            mime_type="text/csv",
            file_extension=".csv",
            size_bytes=1,
            storage_path="C:/tmp/owned.csv",
            status="uploaded",
        )
        foreign_file = UploadedFile(
            user_id=self.other.id,
            original_filename="foreign.csv",
            stored_filename="foreign.csv",
            mime_type="text/csv",
            file_extension=".csv",
            size_bytes=1,
            storage_path="C:/tmp/foreign.csv",
            status="uploaded",
        )
        db.session.add_all([owned_file, foreign_file])
        db.session.commit()

        run = self._run(plan={"knowledge_base_id": foreign_kb.id})
        run.status = "partial"
        task = AgentRunTask(
            run_id=run.id,
            user_id=self.user.id,
            step_id="step_1",
            agent_name="data",
            task="analyze the file",
            status="failed",
            execution_context={
                "input_payload": {
                    "message": "analyze the attached data file",
                    "requested_model": "gemini",
                },
                "knowledge_base_id": owned_kb.id,
                "uploaded_file_ids": [owned_file.id, foreign_file.id],
                "dependency_results": [],
            },
        )
        db.session.add(task)
        db.session.commit()

        captured = {}

        def fake_run(context, **kwargs):
            captured["metadata"] = dict(context.metadata)
            captured["message"] = context.message
            return fake_supervisor_result()

        with patch.object(AgentSupervisor, "run", side_effect=fake_run):
            response = self.client.post(
                f"/api/agents/runs/{run.id}/resume",
                headers=self.headers,
                json={"idempotency_key": "restore-key"},
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            captured["metadata"]["knowledge_base_id"], owned_kb.id
        )
        self.assertEqual(captured["metadata"]["file_id"], owned_file.id)
        self.assertIn(
            "analyze the attached data file", captured["message"]
        )

        db.session.refresh(task)
        self.assertEqual(
            task.execution_context["last_retry_key"], "restore-key"
        )

    def test_resume_marks_uncertain_action(self):
        run = self._run()
        run.status = "partial"
        task = AgentRunTask(
            run_id=run.id,
            user_id=self.user.id,
            step_id="step_1",
            agent_name="data",
            task="calculate 6 * 7",
            status="failed",
            attempts=1,
        )
        db.session.add(task)
        db.session.commit()

        action = AgentActionRecord(
            run_id=run.id,
            task_id=task.id,
            user_id=self.user.id,
            action_name="retry_data",
            idempotency_key=f"{run.id}:{task.id}:retry_data",
            status="executing",
        )
        db.session.add(action)
        db.session.commit()

        with patch.object(AgentSupervisor, "run") as resumed:
            response = self.client.post(
                f"/api/agents/runs/{run.id}/resume",
                headers=self.headers,
            )

        self.assertEqual(response.status_code, 200)
        resumed.assert_not_called()

        db.session.refresh(task)
        self.assertEqual(task.status, "uncertain")
        self.assertIn("unknown", (task.error or "").lower())

        db.session.refresh(action)
        self.assertEqual(action.status, "unknown")

    def test_resume_rejects_unavailable_agent(self):
        run = self._run()
        run.status = "partial"
        task = AgentRunTask(
            run_id=run.id,
            user_id=self.user.id,
            step_id="step_1",
            agent_name="ghost_agent",
            task="do something",
            status="failed",
        )
        db.session.add(task)
        db.session.commit()

        with patch.object(AgentSupervisor, "run") as resumed:
            response = self.client.post(
                f"/api/agents/runs/{run.id}/resume",
                headers=self.headers,
            )

        self.assertEqual(response.status_code, 200)
        resumed.assert_not_called()
        db.session.refresh(task)
        self.assertEqual(task.status, "failed")
        self.assertIn("no longer available", task.error)

    def test_reconcile_action_endpoint(self):
        run = self._run()

        def make_unknown():
            record = AgentActionRecord(
                run_id=run.id,
                user_id=self.user.id,
                action_name="manual",
                idempotency_key=f"{run.id}:run:manual-{uuid.uuid4().hex}"[:220],
                status="unknown",
            )
            db.session.add(record)
            db.session.commit()
            return record

        action = make_unknown()

        response = self.client.post(
            f"/api/agents/actions/{action.id}/reconcile",
            headers=self.other_headers,
            json={"status": "succeeded"},
        )
        self.assertEqual(response.status_code, 403)

        response = self.client.post(
            f"/api/agents/actions/{action.id}/reconcile",
            headers=self.headers,
            json={"status": "maybe"},
        )
        self.assertEqual(response.status_code, 400)

        response = self.client.post(
            f"/api/agents/actions/{action.id}/reconcile",
            headers=self.headers,
            json={"status": "succeeded", "note": "manually checked"},
        )
        self.assertEqual(response.status_code, 400)

        response = self.client.post(
            f"/api/agents/actions/{action.id}/reconcile",
            headers=self.headers,
            json={
                "status": "succeeded",
                "note": "manually checked",
                "confirm": True,
            },
        )
        self.assertEqual(response.status_code, 200)
        body = response.get_json()["action"]
        self.assertEqual(body["status"], "succeeded")
        self.assertEqual(body["reconciliation_log"][0]["decision"], "succeeded")

        response = self.client.post(
            f"/api/agents/actions/{action.id}/reconcile",
            headers=self.headers,
            json={"status": "failed", "confirm": True},
        )
        self.assertEqual(response.status_code, 409)

    def test_run_events_stream(self):
        run = self._run()
        db.session.add(AgentMessageRecord(
            task_id=run.task_id,
            run_id=run.id,
            user_id=self.user.id,
            sender="dispatcher",
            recipient="data",
            message_type="task_assignment",
            content="do it",
        ))
        db.session.add(AgentExecutionRecord(
            run_id=run.id,
            user_id=self.user.id,
            agent_name="data",
            step_id="step_1",
            attempt=1,
            status="completed",
        ))
        db.session.commit()

        response = self.client.get(
            f"/api/agents/runs/{run.id}/events", headers=self.headers
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("text/event-stream", response.mimetype)
        body = response.get_data(as_text=True)
        self.assertIn("event: message", body)
        self.assertIn("event: execution", body)
        self.assertIn("event: done", body)

        foreign = AgentRunStore.create_run(
            user_id=self.other.id,
            conversation_id=None,
            task_id="task_foreign",
            message="x",
            requested_model="auto",
        )
        response = self.client.get(
            f"/api/agents/runs/{foreign.id}/events", headers=self.headers
        )
        self.assertEqual(response.status_code, 404)


if __name__ == "__main__":
    unittest.main()
