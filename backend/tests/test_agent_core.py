import json
import os
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from config import Config  # noqa: E402

Config.SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
Config.JWT_SECRET_KEY = "test-jwt-secret-key-for-unit-tests"
Config.SECRET_KEY = "test-secret-key"

from flask_jwt_extended import create_access_token  # noqa: E402

from app import create_app  # noqa: E402
from app.agents.contracts import (  # noqa: E402
    ExecutionPlan,
    PlanStep,
    Reflection,
    StepOutcome,
    TaskStatus,
)
from app.agents.decision_engine import (  # noqa: E402
    AutonomousDecisionEngine,
    AutonomyPolicy,
    DecisionContext,
    DecisionStrategy,
    OutcomeAction,
    RiskLevel,
)
from app.agents.executor import PlanExecutor  # noqa: E402
from app.agents.orchestrator import AgentOrchestrator  # noqa: E402
from app.agents.planner import (  # noqa: E402
    AgentPlanner,
    TaskDecomposer,
    extract_arithmetic_expression,
    extract_arithmetic_expressions,
    split_request_clauses,
)
from app.agents.provider_runtime import RouteDecision  # noqa: E402
from app.extensions import db  # noqa: E402
from app.models import (  # noqa: E402
    Conversation,
    DocumentSession,
    Message,
    ToolExecution,
    UploadedFile,
    User,
    UserMemory,
    UserSettings,
)


class FakeRuntime:
    """Deterministic provider runtime for tests (no network/models)."""

    def __init__(
        self,
        *,
        answers=None,
        message_responses=None,
        stream_text="Final answer.",
    ):
        self.answers = list(answers or ["The result is ready."])
        self.message_responses = list(message_responses or [])
        self.stream_text = stream_text
        self.answer_calls = []
        self.generate_calls = []

    def resolve_route(self, message, requested_model="agent"):
        return RouteDecision(
            mode="local",
            provider="ollama",
            model_name="fake-local-model",
            classification={
                "intent": "local",
                "provider": "ollama",
                "web_search": False,
                "research": False,
                "reason": "Fake runtime.",
            },
            model_override=None,
        )

    def generate_answer(
        self,
        prompt,
        *,
        mode="local",
        context=None,
        model_override=None,
    ):
        self.answer_calls.append(
            {
                "prompt": prompt,
                "mode": mode,
                "context": context,
                "model_override": model_override,
            }
        )
        answer = self.answers.pop(0) if self.answers else "Final answer."
        return {
            "answer": answer,
            "provider": "ollama",
            "model": "fake-local-model",
            "sources": [],
            "grounded": False,
            "classification": {
                "intent": "agent",
                "provider": "ollama",
            },
        }

    def generate_messages(self, messages, *, provider, model=None):
        self.generate_calls.append(list(messages))
        if self.message_responses:
            return self.message_responses.pop(0)
        return {
            "content": "Direct answer.",
            "provider": provider,
            "model": model or "fake-local-model",
        }

    def stream_messages(self, messages, *, provider, model=None):
        yield self.stream_text


class AgentCoreTestCase(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.app = create_app()
        self.app.config.update(
            TESTING=True,
            SQLALCHEMY_DATABASE_URI="sqlite:///:memory:",
            JWT_SECRET_KEY="test-jwt-secret-key-for-unit-tests",
            SECRET_KEY="test-secret-key",
            UPLOAD_FOLDER=self.temp_dir.name,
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
            user_id=self.user.id,
            title="Agent Test",
            memory_enabled=True,
        )
        db.session.add(self.conversation)
        db.session.commit()

        self.token = create_access_token(identity=str(self.user.id))
        self.client = self.app.test_client()

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        self.ctx.pop()
        self.temp_dir.cleanup()

    def _auth_headers(self):
        return {"Authorization": f"Bearer {self.token}"}

    @staticmethod
    def _route(
        mode="local",
        *,
        web=False,
        research=False,
        intent="local",
        provider="ollama",
    ):
        return SimpleNamespace(
            mode=mode,
            provider=provider,
            model_name="fake-model",
            classification={
                "intent": intent,
                "provider": provider,
                "web_search": web,
                "research": research,
                "confidence": 0.8,
                "reason": "test route",
            },
        )

    def _new_conversation(self, title="Fresh"):
        conversation = Conversation(
            user_id=self.user.id,
            title=title,
            memory_enabled=True,
        )
        db.session.add(conversation)
        db.session.commit()
        return conversation

    def _add_document(self, original_filename, stored_filename, content=None):
        uploaded = UploadedFile(
            user_id=self.user.id,
            conversation_id=self.conversation.id,
            original_filename=original_filename,
            stored_filename=stored_filename,
            mime_type="text/plain",
            file_extension=".txt",
            size_bytes=len((content or "").encode()),
            storage_path=os.path.join(self.temp_dir.name, str(self.user.id), stored_filename),
            status="processed",
        )
        db.session.add(uploaded)
        db.session.flush()
        db.session.add(
            DocumentSession(
                conversation_id=self.conversation.id,
                uploaded_file_id=uploaded.id,
            )
        )
        db.session.commit()

        if content is not None:
            user_dir = os.path.join(self.temp_dir.name, str(self.user.id))
            os.makedirs(user_dir, exist_ok=True)
            with open(os.path.join(user_dir, stored_filename), "w", encoding="utf-8") as f:
                f.write(content)
        return uploaded

    # -- planner ----------------------------------------------------------
    def test_planner_extracts_real_arguments(self):
        self.assertEqual(
            extract_arithmetic_expression("calculate 15% of 2,500"),
            "(15 / 100) * 2500",
        )
        self.assertEqual(
            extract_arithmetic_expression("What is 12000 / 24?"),
            "12000 / 24",
        )
        self.assertIsNone(extract_arithmetic_expression("Tell me a joke."))
        self.assertIsNone(
            extract_arithmetic_expression("What is the capital of France?")
        )

        planner = AgentPlanner(user_id=self.user.id)
        plan = planner.plan("What is 12000 / 24? Also what time is it?")
        self.assertEqual(plan.intent, "multi_step")
        tools = [step.tool for step in plan.steps]
        self.assertIn("calculator", tools)
        self.assertIn("current_time", tools)
        calc_step = next(step for step in plan.steps if step.tool == "calculator")
        self.assertEqual(calc_step.arguments, {"expression": "12000 / 24"})

        empty_plan = planner.plan("Write me a poem about the ocean.")
        self.assertTrue(empty_plan.is_empty)

    def test_planner_never_plans_confirmation_gated_tool(self):
        planner = AgentPlanner(user_id=self.user.id)
        # "calculation" requires confirmation and must not be auto-planned.
        plan = planner.plan(
            "run python code to compute something",
            available_tools=["calculation", "calculator"],
        )
        self.assertNotIn("calculation", plan.tool_names)

    def test_planner_reflects_on_outcomes(self):
        planner = AgentPlanner(user_id=self.user.id)
        plan = planner.plan("calculate 2 + 2")
        executor = PlanExecutor()
        outcomes = executor.execute(
            plan,
            user_id=self.user.id,
            conversation_id=self.conversation.id,
        )
        self.assertEqual(outcomes[0].status, "success")
        self.assertEqual(outcomes[0].result["result"], 4)
        reflection = planner.reflect(outcomes, "calculate 2 + 2")
        self.assertEqual(reflection.verdict, "complete")

    # -- deterministic plan execution ------------------------------------
    def test_agent_run_executes_plan_and_persists_tool_calls(self):
        runtime = FakeRuntime(answers=["The answer is 4."])
        orchestrator = AgentOrchestrator(runtime=runtime)

        payload = orchestrator.run(
            user=self.user,
            conversation_id=self.conversation.id,
            message="calculate 2 + 2",
            requested_model="agent",
        )

        self.assertTrue(payload["success"])
        self.assertTrue(payload["agent_mode"])
        self.assertEqual(payload["answer"], "The answer is 4.")
        self.assertEqual(payload["tools"], ["calculator"])
        self.assertEqual(payload["tool_calls"][0]["name"], "calculator")
        self.assertEqual(payload["tool_calls"][0]["status"], "success")
        self.assertEqual(payload["tool_calls"][0]["result_summary"], "4")

        # Tool output was included in the answer-generation prompt.
        call = runtime.answer_calls[0]
        self.assertIn("[Tool: calculator]", call["prompt"])
        self.assertIn("4", call["prompt"])

        # Assistant message persisted with structured tool calls.
        message = (
            Message.query.filter_by(
                conversation_id=self.conversation.id,
                role="assistant",
            )
            .order_by(Message.id.desc())
            .first()
        )
        self.assertIsNotNone(message)
        self.assertEqual(message.content, "The answer is 4.")
        self.assertEqual(message.tool_calls[0]["name"], "calculator")

        # Tool execution was audited.
        execution = ToolExecution.query.filter_by(
            user_id=self.user.id,
            tool_name="calculator",
        ).first()
        self.assertIsNotNone(execution)
        self.assertEqual(execution.status, "success")

    def test_agent_stream_emits_plan_tool_token_done_events(self):
        runtime = FakeRuntime(answers=["4 is the answer."])
        orchestrator = AgentOrchestrator(runtime=runtime)

        events = list(
            orchestrator.stream(
                user=self.user,
                conversation_id=self.conversation.id,
                message="calculate 2 + 2",
                requested_model="agent",
            )
        )
        names = [name for name, _ in events]

        self.assertEqual(names[0], "start")
        self.assertIn("plan", names)
        self.assertIn("tool_start", names)
        self.assertIn("tool_result", names)
        self.assertIn("reflection", names)
        self.assertIn("token", names)
        self.assertEqual(names[-1], "done")

        done = events[-1][1]
        self.assertTrue(done["success"])
        self.assertTrue(done["agent_mode"])
        self.assertEqual(done["tools"], ["calculator"])
        self.assertEqual(done["assistant_message"]["content"], "4 is the answer.")

        tokens = "".join(
            payload["content"] for name, payload in events if name == "token"
        )
        self.assertEqual(tokens.strip(), "4 is the answer.")

    def test_agent_uses_memory_and_preferences_in_context(self):
        db.session.add(
            UserMemory(
                user_id=self.user.id,
                content="User prefers answers in metric units.",
                category="preference",
                is_active=True,
            )
        )
        db.session.add(
            UserSettings(
                user_id=self.user.id,
                response_style="concise",
                language="en",
            )
        )
        db.session.commit()

        runtime = FakeRuntime(answers=["Answer."])
        orchestrator = AgentOrchestrator(runtime=runtime)
        orchestrator.run(
            user=self.user,
            conversation_id=self.conversation.id,
            message="calculate 10 * 10",
            requested_model="agent",
        )
        context = runtime.answer_calls[0]["context"] or ""
        self.assertIn("User prefers answers in metric units.", context)
        self.assertIn("concise", context)

        # When conversation memory is disabled, saved memory is not injected.
        self.conversation.memory_enabled = False
        db.session.commit()
        runtime2 = FakeRuntime(answers=["Answer."])
        AgentOrchestrator(runtime=runtime2).run(
            user=self.user,
            conversation_id=self.conversation.id,
            message="calculate 10 * 10",
            requested_model="agent",
        )
        self.assertNotIn(
            "User prefers answers in metric units.",
            runtime2.answer_calls[0]["context"] or "",
        )

    def test_agent_reads_attached_document_and_rejects_traversal(self):
        self._add_document("notes.txt", "abc123.txt", content="hello agent")
        runtime = FakeRuntime(answers=["The file says hello agent."])
        orchestrator = AgentOrchestrator(runtime=runtime)

        payload = orchestrator.run(
            user=self.user,
            conversation_id=self.conversation.id,
            message="Read notes.txt",
            requested_model="agent",
        )
        self.assertTrue(payload["success"])
        self.assertEqual(payload["tools"], ["file_read"])
        self.assertEqual(payload["tool_calls"][0]["status"], "success")
        self.assertIn("hello agent", runtime.answer_calls[0]["prompt"])

        # Path traversal is rejected by the file_read tool.
        from app.services.tool_execution_service import ToolExecutionService

        result = ToolExecutionService.execute(
            user_id=self.user.id,
            tool_name="file_read",
            arguments={"file_path": "../secret.txt"},
            conversation_id=self.conversation.id,
        )
        self.assertFalse(result["success"])

    def test_failed_tool_steps_are_reflected_and_answered_gracefully(self):
        # Document metadata exists but the stored file is missing.
        self._add_document("missing.txt", "missing.txt", content=None)
        runtime = FakeRuntime(answers=["I could not read the file."])
        orchestrator = AgentOrchestrator(runtime=runtime)

        events = list(
            orchestrator.stream(
                user=self.user,
                conversation_id=self.conversation.id,
                message="Read missing.txt",
                requested_model="agent",
            )
        )
        reflections = [payload for name, payload in events if name == "reflection"]
        self.assertEqual(reflections[0]["verdict"], "abort")
        done = events[-1][1]
        self.assertTrue(done["success"])
        self.assertEqual(done["tool_calls"][0]["status"], "failed")
        self.assertIn(
            "[Tool: file_read] failed",
            runtime.answer_calls[0]["prompt"],
        )

    # -- model-driven fallback -------------------------------------------
    def test_model_driven_tool_call_loop_executes_registered_tool(self):
        runtime = FakeRuntime(
            message_responses=[
                {
                    "content": (
                        '<TOOL_CALL>{"name": "calculator", '
                        '"arguments": {"expression": "6 * 7"}}</TOOL_CALL>'
                    ),
                    "provider": "ollama",
                    "model": "fake-local-model",
                },
                {
                    "content": "Here is the answer.",
                    "provider": "ollama",
                    "model": "fake-local-model",
                },
            ],
            stream_text="Here is the answer.",
        )
        orchestrator = AgentOrchestrator(runtime=runtime)
        events = list(
            orchestrator.stream(
                user=self.user,
                conversation_id=self.conversation.id,
                message="What is six times seven?",
                requested_model="agent",
            )
        )
        names = [name for name, _ in events]
        self.assertIn("tool_start", names)
        self.assertIn("tool_result", names)
        done = events[-1][1]
        self.assertEqual(done["assistant_message"]["content"], "Here is the answer.")
        self.assertEqual(done["tool_calls"][0]["name"], "calculator")
        self.assertEqual(done["tool_calls"][0]["status"], "success")

    def test_confirmation_gated_tool_is_not_executed_automatically(self):
        runtime = FakeRuntime(
            message_responses=[
                {
                    "content": (
                        '<TOOL_CALL>{"name": "calculation", '
                        '"arguments": {"code": "2 + 2"}}</TOOL_CALL>'
                    ),
                    "provider": "ollama",
                    "model": "fake-local-model",
                },
                {
                    "content": "I need approval for that tool.",
                    "provider": "ollama",
                    "model": "fake-local-model",
                },
            ],
            stream_text="I need approval for that tool.",
        )
        orchestrator = AgentOrchestrator(runtime=runtime)
        events = list(
            orchestrator.stream(
                user=self.user,
                conversation_id=self.conversation.id,
                message="Run the calculation tool",
                requested_model="agent",
            )
        )
        names = [name for name, _ in events]
        self.assertIn("confirmation_required", names)
        self.assertIn("tool_error", names)
        self.assertNotIn("tool_start", names)
        self.assertIsNone(
            ToolExecution.query.filter_by(tool_name="calculation").first()
        )

    def test_confirmation_gated_tool_runs_after_human_approval(self):
        from app.services.approval_service import ApprovalService

        runtime = FakeRuntime(
            message_responses=[
                {
                    "content": (
                        '<TOOL_CALL>{"name": "calculation", '
                        '"arguments": {"code": "2 + 2"}}</TOOL_CALL>'
                    ),
                    "provider": "ollama",
                    "model": "fake-local-model",
                },
                {
                    "content": "The calculation was approved and ran.",
                    "provider": "ollama",
                    "model": "fake-local-model",
                },
            ],
            stream_text="The calculation was approved and ran.",
        )
        orchestrator = AgentOrchestrator(runtime=runtime)

        events = []
        approval_id = None

        stream = orchestrator.stream(
            user=self.user,
            conversation_id=self.conversation.id,
            message="Run the calculation tool",
            requested_model="agent",
            allow_approval=True,
        )

        # The worker blocks while waiting, so the consumer can approve.
        for name, payload in stream:
            events.append((name, payload))
            if name == "approval_required":
                approval_id = payload["approval_id"]
                ApprovalService.resolve(
                    approval_id, self.user.id, "approve"
                )
            if name == "done":
                break

        names = [name for name, _ in events]
        self.assertIn("approval_required", names)
        self.assertIn("approval_resolved", names)
        self.assertIn("tool_start", names)
        self.assertTrue(
            next(
                payload
                for name, payload in events
                if name == "approval_resolved"
            )["approved"]
        )
        execution = ToolExecution.query.filter_by(
            tool_name="calculation"
        ).first()
        self.assertIsNotNone(execution)
        done = events[-1][1]
        self.assertEqual(
            done["assistant_message"]["content"],
            "The calculation was approved and ran.",
        )

    def test_approval_callback_requires_opt_in_and_can_deny(self):
        import threading
        import time

        from app.services.approval_service import ApprovalService

        orchestrator = AgentOrchestrator(runtime=FakeRuntime())

        self.assertIsNone(
            orchestrator._approval_callback(
                user=self.user,
                conversation=self.conversation,
                emit=lambda name, payload: None,
                allow_approval=False,
            )
        )

        events = []
        results = []

        from types import SimpleNamespace

        # Created inside the app context (as the orchestrator's worker does),
        # then invoked from another thread. The callback only needs IDs.
        callback = orchestrator._approval_callback(
            user=SimpleNamespace(id=self.user.id),
            conversation=SimpleNamespace(id=self.conversation.id),
            emit=lambda name, payload: events.append((name, payload)),
            allow_approval=True,
        )
        self.assertIsNotNone(callback)

        def run_callback():
            results.append(
                callback(
                    {"name": "calculation", "arguments": {"code": "2 + 2"}}
                )
            )

        thread = threading.Thread(target=run_callback)
        thread.start()

        deadline = time.time() + 5
        while not events and time.time() < deadline:
            time.sleep(0.01)

        self.assertTrue(events)
        ApprovalService.resolve(
            events[0][1]["approval_id"], self.user.id, "deny"
        )
        thread.join(5)

        self.assertEqual(results, [False])
        self.assertEqual(
            [name for name, _ in events],
            ["approval_required", "approval_resolved"],
        )
        self.assertFalse(events[-1][1]["approved"])

    # -- HTTP API integration --------------------------------------------
    def test_unified_chat_agent_mode_streams_sse(self):
        runtime = FakeRuntime(answers=["SSE answer."])
        with patch(
            "app.agents.orchestrator.ProviderRuntime",
            return_value=runtime,
        ):
            response = self.client.post(
                "/api/chat",
                headers=self._auth_headers(),
                json={
                    "conversation_id": self.conversation.id,
                    "message": "calculate 2 + 2",
                    "mode": "agent",
                },
            )
        self.assertEqual(response.status_code, 200)
        self.assertIn("text/event-stream", response.mimetype)
        body = response.get_data(as_text=True)
        for event_name in (
            "event: start",
            "event: decision",
            "event: plan",
            "event: tool_start",
            "event: tool_result",
            "event: token",
            "event: done",
        ):
            self.assertIn(event_name, body)

    def test_dedicated_agent_endpoint_non_stream(self):
        runtime = FakeRuntime(answers=["Agent endpoint answer."])
        with patch(
            "app.agents.orchestrator.ProviderRuntime",
            return_value=runtime,
        ):
            response = self.client.post(
                "/api/chat/agent",
                headers=self._auth_headers(),
                json={
                    "conversation_id": self.conversation.id,
                    "message": "calculate 3 * 3",
                    "stream": False,
                },
            )
        self.assertEqual(response.status_code, 200)
        data = response.get_json()
        self.assertTrue(data["success"])
        self.assertTrue(data["agent_mode"])
        self.assertEqual(data["answer"], "Agent endpoint answer.")
        self.assertEqual(data["tools"], ["calculator"])

    # -- task decomposition / planner enhancements -----------------------
    def test_planner_decomposes_clauses_and_builds_dependencies(self):
        clauses = split_request_clauses(
            "Calculate 2 + 2 and 3 * 4, then what time is it?"
        )
        self.assertEqual(
            [clause for clause, _ in clauses],
            ["Calculate 2 + 2", "3 * 4", "what time is it?"],
        )
        self.assertTrue(clauses[-1][1])
        self.assertFalse(clauses[0][1])
        self.assertEqual(
            extract_arithmetic_expressions("calculate 2 + 2 and 3 * 4"),
            ["2 + 2", "3 * 4"],
        )

        planner = AgentPlanner(user_id=self.user.id)
        multi = planner.plan("Calculate 2 + 2 and 3 * 4")
        self.assertEqual(multi.source, "rule")
        self.assertEqual(multi.intent, "multi_step")
        self.assertEqual(multi.task_count, 2)
        self.assertEqual(
            [step.arguments for step in multi.steps],
            [{"expression": "2 + 2"}, {"expression": "3 * 4"}],
        )
        self.assertEqual(
            multi.dependency_map(),
            {"step_1": [], "step_2": []},
        )

        # Decimal values must not be split at the decimal point.
        decimal = planner.plan("calculate 2.5 + 1.5")
        self.assertEqual(decimal.task_count, 1)
        self.assertEqual(
            decimal.steps[0].arguments, {"expression": "2.5 + 1.5"}
        )

        documents = [
            {
                "id": 1,
                "user_id": self.user.id,
                "original_filename": "notes.txt",
                "stored_filename": "stored-notes.txt",
            }
        ]
        chained = planner.plan(
            "Read notes.txt then calculate 2 + 2", documents=documents
        )
        self.assertEqual(chained.tool_names, ["file_read", "calculator"])
        self.assertEqual(
            chained.steps[0].arguments,
            {"file_path": f"{self.user.id}/stored-notes.txt"},
        )
        self.assertEqual(chained.steps[1].depends_on, [chained.steps[0].id])

        facade = TaskDecomposer(planner=planner)
        self.assertEqual(
            facade.decompose("calculate 4 * 5").tool_names, ["calculator"]
        )
        self.assertEqual(TaskStatus.PENDING.value, "pending")

    def test_dependent_task_is_skipped_when_prerequisite_fails(self):
        self._add_document("missing.txt", "missing.txt", content=None)
        runtime = FakeRuntime(answers=["I could not complete both steps."])
        orchestrator = AgentOrchestrator(runtime=runtime)

        events = list(
            orchestrator.stream(
                user=self.user,
                conversation_id=self.conversation.id,
                message="Read missing.txt then calculate 2 + 2",
                requested_model="agent",
            )
        )
        tool_results = [
            payload for name, payload in events if name == "tool_result"
        ]
        self.assertEqual(
            [payload["status"] for payload in tool_results],
            ["failed", "skipped"],
        )
        self.assertEqual(tool_results[1]["tool_name"], "calculator")
        self.assertEqual(
            ToolExecution.query.filter_by(tool_name="calculator").count(), 0
        )
        reflection = next(
            payload for name, payload in events if name == "reflection"
        )
        self.assertEqual(reflection["verdict"], "abort")
        done = events[-1][1]
        self.assertEqual(
            [call["status"] for call in done["tool_calls"]],
            ["failed", "skipped"],
        )

    def test_model_plan_is_validated_against_registry_and_schema(self):
        planner = AgentPlanner(user_id=self.user.id)
        documents = [
            {
                "user_id": self.user.id,
                "original_filename": "notes.txt",
                "stored_filename": "abc123.txt",
            }
        ]
        payload = {
            "intent": "math_and_file",
            "reasoning": "Compute then read the notes.",
            "steps": [
                {
                    "id": "calc",
                    "tool": "calculator",
                    "arguments": {"expression": "2 + 2"},
                },
                {
                    "id": "dangerous",
                    "tool": "calculation",
                    "arguments": {"code": "print(1)"},
                },
                {"id": "mystery", "tool": "web_search", "arguments": {}},
                {
                    "id": "bad_math",
                    "tool": "calculator",
                    "arguments": {"expression": "2 +"},
                },
                {
                    "id": "extra_arg",
                    "tool": "current_time",
                    "arguments": {"timezone": "UTC"},
                },
                {
                    "id": "read",
                    "tool": "file_read",
                    "arguments": {"file_path": "notes.txt"},
                    "depends_on": ["calc"],
                },
                {
                    "id": "blocked",
                    "tool": "current_time",
                    "arguments": {},
                    "depends_on": ["dangerous"],
                },
            ],
        }

        plan = planner.plan_from_model(payload, documents=documents)
        self.assertEqual(plan.source, "model")
        self.assertEqual(plan.intent, "math_and_file")
        self.assertEqual([step.id for step in plan.steps], ["calc", "read"])
        self.assertEqual(plan.steps[1].depends_on, ["calc"])
        self.assertEqual(
            plan.steps[1].arguments,
            {"file_path": f"{self.user.id}/abc123.txt"},
        )
        self.assertTrue(planner.last_validation_errors)
        self.assertTrue(
            any(
                "calculation" in error
                for error in planner.last_validation_errors
            )
        )

        # Fenced JSON strings are parsed as well.
        fenced = planner.plan_from_model(
            "```json\n"
            + json.dumps(
                {
                    "steps": [
                        {
                            "tool": "calculator",
                            "arguments": {"expression": "6 * 7"},
                        }
                    ]
                }
            )
            + "\n```"
        )
        self.assertEqual(fenced.source, "model")
        self.assertEqual(
            fenced.steps[0].arguments, {"expression": "6 * 7"}
        )

        # Cycles and unknown dependencies are rejected.
        cyclic = planner.plan_from_model(
            {
                "steps": [
                    {
                        "id": "a",
                        "tool": "current_time",
                        "arguments": {},
                        "depends_on": ["b"],
                    },
                    {
                        "id": "b",
                        "tool": "current_time",
                        "arguments": {},
                        "depends_on": ["a"],
                    },
                ]
            }
        )
        self.assertTrue(cyclic.is_empty)
        self.assertEqual(cyclic.source, "empty")
        self.assertTrue(
            any("cycle" in error for error in planner.last_validation_errors)
        )

        self.assertTrue(planner.plan_from_model("not json").is_empty)

    def test_model_planner_prompt_and_generate_function(self):
        planner = AgentPlanner(user_id=self.user.id, max_steps=3)
        prompt = planner.build_planner_prompt(
            "do something",
            available_tools=planner.available_tool_names(),
        )
        self.assertIn('"name": "calculator"', prompt)
        self.assertNotIn('"name": "calculation"', prompt)
        self.assertIn("at most 3 tasks", prompt)

        seen_prompts = []

        def generate(planner_prompt):
            seen_prompts.append(planner_prompt)
            return {
                "content": json.dumps(
                    {
                        "steps": [
                            {
                                "tool": "calculator",
                                "arguments": {"expression": "9 * 9"},
                            }
                        ]
                    }
                )
            }

        plan = planner.plan_with_model("what is nine times nine", generate)
        self.assertEqual(plan.source, "model")
        self.assertEqual(plan.steps[0].tool, "calculator")
        self.assertEqual(len(seen_prompts), 1)

        failing = planner.plan_with_model(
            "x", lambda _prompt: (_ for _ in ()).throw(RuntimeError("down"))
        )
        self.assertTrue(failing.is_empty)
        self.assertIn("Model planner failed", failing.reasoning)

    def test_orchestrator_opt_in_model_planning_path(self):
        plan_json = json.dumps(
            {
                "intent": "calculation",
                "reasoning": "Multiply with a tool.",
                "steps": [
                    {
                        "tool": "calculator",
                        "arguments": {"expression": "6 * 7"},
                    }
                ],
            }
        )
        runtime = FakeRuntime(
            message_responses=[
                {
                    "content": plan_json,
                    "provider": "ollama",
                    "model": "fake-local-model",
                }
            ],
            answers=["The answer is 42."],
        )
        orchestrator = AgentOrchestrator(
            runtime=runtime, use_model_planner=True
        )
        events = list(
            orchestrator.stream(
                user=self.user,
                conversation_id=self.conversation.id,
                message="Please multiply six by seven.",
                requested_model="agent",
            )
        )
        plan_event = next(payload for name, payload in events if name == "plan")
        self.assertEqual(plan_event["source"], "model")
        self.assertEqual(plan_event["task_count"], 1)
        self.assertEqual(plan_event["dependency_map"], {"step_1": []})
        done = events[-1][1]
        self.assertEqual(done["tools"], ["calculator"])
        self.assertIn("42", runtime.answer_calls[0]["prompt"])
        self.assertIn("AVAILABLE TOOLS", runtime.generate_calls[0][1]["content"])

    def test_executor_auto_retries_transient_failures_with_backoff(self):
        from unittest.mock import patch

        from app.agents.executor import retry_delay_ms

        class TransientThenOk:
            def __init__(self, error="503 service unavailable"):
                self.calls = 0
                self.error = error

            def execute(
                self, *, user_id, tool_name, arguments, conversation_id=None
            ):
                self.calls += 1
                if self.calls == 1:
                    return {"success": False, "error": self.error}
                return {
                    "success": True,
                    "execution_id": self.calls,
                    "result": {"result": 4},
                }

        plan = ExecutionPlan(
            steps=[
                PlanStep(
                    id="s1",
                    tool="calculator",
                    arguments={"expression": "2 + 2"},
                )
            ]
        )

        # Backoff math is capped and exponential.
        self.assertEqual(retry_delay_ms(1, 100, 150), 100)
        self.assertEqual(retry_delay_ms(2, 100, 150), 150)
        self.assertEqual(retry_delay_ms(3, 100, 150), 150)
        self.assertEqual(retry_delay_ms(1, 0, 0), 0)

        # Enabled by default: one automatic retry for transient errors.
        self.app.config["AGENT_AUTO_RETRY_TRANSIENT"] = True
        self.app.config["AGENT_TOOL_RETRY_BACKOFF_MS"] = 0
        service = TransientThenOk()
        events = []
        outcomes = PlanExecutor(tool_service=service).execute(
            plan,
            user_id=self.user.id,
            conversation_id=self.conversation.id,
            emit=lambda name, payload: events.append((name, payload)),
        )
        self.assertEqual(service.calls, 2)
        self.assertTrue(outcomes[0].succeeded)
        retries = [payload for name, payload in events if name == "tool_retry"]
        self.assertEqual(len(retries), 1)
        self.assertTrue(retries[0]["auto"])
        self.assertTrue(retries[0]["retryable"])
        self.assertEqual(retries[0]["attempt"], 1)
        self.assertEqual(retries[0]["retry_in_ms"], 0)

        # Permanent errors are not retried automatically.
        service = TransientThenOk(error="file not found")
        events = []
        outcomes = PlanExecutor(tool_service=service).execute(
            plan,
            user_id=self.user.id,
            conversation_id=self.conversation.id,
            emit=lambda name, payload: events.append((name, payload)),
        )
        self.assertEqual(service.calls, 1)
        self.assertFalse(outcomes[0].succeeded)
        self.assertNotIn("tool_retry", [name for name, _ in events])

        # The feature can be disabled.
        self.app.config["AGENT_AUTO_RETRY_TRANSIENT"] = False
        service = TransientThenOk()
        PlanExecutor(tool_service=service).execute(
            plan,
            user_id=self.user.id,
            conversation_id=self.conversation.id,
        )
        self.assertEqual(service.calls, 1)
        self.app.config["AGENT_AUTO_RETRY_TRANSIENT"] = True

        # Explicit retries sleep with exponential backoff.
        self.app.config["AGENT_TOOL_RETRY_BACKOFF_MS"] = 100
        self.app.config["AGENT_TOOL_RETRY_BACKOFF_MAX_MS"] = 150

        class AlwaysFails:
            def __init__(self):
                self.calls = 0

            def execute(self, **kwargs):
                self.calls += 1
                return {"success": False, "error": "timeout"}

        service = AlwaysFails()
        plan2 = ExecutionPlan(
            steps=[
                PlanStep(
                    id="s2",
                    tool="calculator",
                    arguments={"expression": "1 + 1"},
                    max_retries=2,
                )
            ]
        )
        with patch("app.agents.executor.time.sleep") as sleep:
            PlanExecutor(tool_service=service).execute(
                plan2,
                user_id=self.user.id,
                conversation_id=self.conversation.id,
            )
        self.assertEqual(service.calls, 3)
        self.assertEqual(
            [call.args[0] for call in sleep.call_args_list],
            [0.1, 0.15],
        )

    def test_executor_topological_order_retries_and_cycles(self):
        class FlakyToolService:
            def __init__(self):
                self.calls = []

            def execute(
                self, *, user_id, tool_name, arguments, conversation_id=None
            ):
                self.calls.append(tool_name)
                if tool_name == "calculator" and self.calls.count(
                    "calculator"
                ) < 2:
                    return {
                        "success": False,
                        "error": "temporary failure",
                        "tool_name": tool_name,
                    }
                return {
                    "success": True,
                    "execution_id": len(self.calls),
                    "tool_name": tool_name,
                    "result": {"result": 4},
                }

        service = FlakyToolService()
        executor = PlanExecutor(tool_service=service)
        plan = ExecutionPlan(
            steps=[
                PlanStep(
                    id="step_2",
                    tool="current_time",
                    arguments={},
                    depends_on=["step_1"],
                ),
                PlanStep(
                    id="step_1",
                    tool="calculator",
                    arguments={"expression": "2 + 2"},
                    max_retries=1,
                ),
            ]
        )
        events = []
        outcomes = executor.execute(
            plan,
            user_id=self.user.id,
            conversation_id=self.conversation.id,
            emit=lambda name, payload: events.append((name, payload)),
        )
        self.assertEqual(
            [outcome.step.id for outcome in outcomes],
            ["step_1", "step_2"],
        )
        self.assertTrue(all(outcome.succeeded for outcome in outcomes))
        self.assertEqual(service.calls, ["calculator", "calculator", "current_time"])
        self.assertIn("tool_retry", [name for name, _ in events])
        self.assertEqual(
            [payload["status"] for name, payload in events if name == "tool_result"],
            ["success", "success"],
        )

        # Optional failures do not abort reflection.
        planner = AgentPlanner(user_id=self.user.id)
        optional_failed = StepOutcome(
            step=PlanStep(
                id="opt",
                tool="file_read",
                arguments={"file_path": "x.txt"},
                optional=True,
            ),
            status="failed",
            error="not found",
        )
        reflection = planner.reflect([optional_failed])
        self.assertEqual(reflection.verdict, "complete")

        # Cyclic tasks are skipped without executing anything.
        cyclic_service = FlakyToolService()
        cyclic_plan = ExecutionPlan(
            steps=[
                PlanStep(
                    id="a",
                    tool="calculator",
                    arguments={"expression": "1 + 1"},
                    depends_on=["b"],
                ),
                PlanStep(
                    id="b",
                    tool="current_time",
                    arguments={},
                    depends_on=["a"],
                ),
            ]
        )
        cyclic_outcomes = PlanExecutor(
            tool_service=cyclic_service
        ).execute(cyclic_plan, user_id=self.user.id)
        self.assertEqual(
            [outcome.status for outcome in cyclic_outcomes],
            ["skipped", "skipped"],
        )
        self.assertEqual(cyclic_service.calls, [])

    # -- autonomous decision engine --------------------------------------
    def test_decision_engine_selects_and_explains_strategies(self):
        engine = AutonomousDecisionEngine()
        planner = AgentPlanner(user_id=self.user.id)
        tools = ["calculator", "current_time", "file_read"]

        plan = planner.plan("calculate 2 + 2")
        plan_context = DecisionContext(
            message="calculate 2 + 2",
            route=self._route(),
            plan=plan,
            available_tools=tools,
        )
        plan_decision = engine.decide(plan_context)
        self.assertEqual(
            plan_decision.strategy, DecisionStrategy.DETERMINISTIC_PLAN
        )
        self.assertGreaterEqual(plan_decision.confidence, 0.9)
        self.assertFalse(plan_decision.requires_confirmation)
        self.assertTrue(plan_decision.decision_id.startswith("dec_"))
        self.assertIn("deterministic_plan", plan_decision.scores)
        self.assertIn("plan_validated", plan_decision.signals)
        serialized = plan_decision.to_dict()
        self.assertEqual(serialized["strategy"], "deterministic_plan")
        self.assertEqual(serialized["risk"], "medium")
        self.assertTrue(serialized["constraints"]["read_only_autonomy"])
        self.assertEqual(serialized["metadata"]["planned_task_count"], 1)

        empty_plan = ExecutionPlan(intent="general", steps=[])

        tool_context = DecisionContext(
            message="What is six times seven?",
            route=self._route(),
            plan=empty_plan,
            available_tools=tools,
        )
        tool_decision = engine.decide(tool_context)
        self.assertEqual(tool_decision.strategy, DecisionStrategy.MODEL_TOOLS)
        self.assertIn(
            DecisionStrategy.DIRECT_ANSWER, tool_decision.fallbacks
        )

        greeting_context = DecisionContext(
            message="hello",
            route=self._route(),
            plan=empty_plan,
            available_tools=tools,
        )
        self.assertEqual(
            engine.decide(greeting_context).strategy,
            DecisionStrategy.DIRECT_ANSWER,
        )

        no_tools_context = DecisionContext(
            message="calculate 2 + 2 without tools",
            route=self._route(),
            plan=plan,
            available_tools=tools,
        )
        no_tools_decision = engine.decide(no_tools_context)
        self.assertEqual(
            no_tools_decision.strategy, DecisionStrategy.DIRECT_ANSWER
        )
        self.assertIn("explicit_no_tools", no_tools_decision.signals)

        confirmation_context = DecisionContext(
            message="Run the calculation tool",
            route=self._route(),
            plan=empty_plan,
            available_tools=tools,
        )
        confirmation_decision = engine.decide(confirmation_context)
        self.assertEqual(
            confirmation_decision.strategy, DecisionStrategy.MODEL_TOOLS
        )
        self.assertTrue(confirmation_decision.requires_confirmation)
        self.assertEqual(confirmation_decision.risk, RiskLevel.HIGH)

        web_context = DecisionContext(
            message="latest news about AI",
            route=self._route(
                mode="web", web=True, intent="web_search"
            ),
            plan=empty_plan,
            available_tools=tools,
        )
        self.assertEqual(
            engine.decide(web_context).strategy,
            DecisionStrategy.WEB_SEARCH,
        )
        no_web_engine = AutonomousDecisionEngine(
            AutonomyPolicy(allow_web=False, allow_research=False)
        )
        self.assertNotEqual(
            no_web_engine.decide(web_context).strategy,
            DecisionStrategy.WEB_SEARCH,
        )

        research_context = DecisionContext(
            message="Research this market in depth",
            route=self._route(
                mode="research",
                web=True,
                research=True,
                intent="deep_research",
            ),
            plan=empty_plan,
            available_tools=tools,
        )
        self.assertEqual(
            engine.decide(research_context).strategy,
            DecisionStrategy.RESEARCH,
        )

        model_plan_context = DecisionContext(
            message="multiply six by seven",
            route=self._route(),
            plan=empty_plan,
            available_tools=tools,
            use_model_planner=True,
        )
        model_plan_decision = engine.decide(model_plan_context)
        self.assertEqual(
            model_plan_decision.strategy, DecisionStrategy.MODEL_PLAN
        )
        self.assertIn(
            DecisionStrategy.MODEL_TOOLS, model_plan_decision.fallbacks
        )
        revised = engine.revise(model_plan_context, model_plan_decision)
        self.assertEqual(
            revised.strategy, DecisionStrategy.MODEL_TOOLS
        )
        self.assertEqual(
            revised.metadata["previous_strategy"], "model_plan"
        )

        tool_disabled_engine = AutonomousDecisionEngine(
            AutonomyPolicy(tool_autonomy_enabled=False)
        )
        self.assertEqual(
            tool_disabled_engine.decide(tool_context).strategy,
            DecisionStrategy.DIRECT_ANSWER,
        )

    def test_decision_engine_clarification_is_opt_in(self):
        empty_plan = ExecutionPlan(intent="general", steps=[])
        context = DecisionContext(
            message="do it",
            route=self._route(),
            plan=empty_plan,
            available_tools=["calculator"],
        )
        default_engine = AutonomousDecisionEngine()
        self.assertNotEqual(
            default_engine.decide(context).strategy,
            DecisionStrategy.CLARIFY,
        )

        clarify_engine = AutonomousDecisionEngine(
            AutonomyPolicy(clarify_on_ambiguity=True)
        )
        clarify_decision = clarify_engine.decide(context)
        self.assertEqual(
            clarify_decision.strategy, DecisionStrategy.CLARIFY
        )
        self.assertTrue(clarify_decision.clarification_question)
        self.assertIn("ambiguous_reference", clarify_decision.signals)

        # Explicit context override enables clarification without policy.
        override_context = DecisionContext(
            message="do it",
            route=self._route(),
            plan=empty_plan,
            available_tools=["calculator"],
            allow_clarification=True,
        )
        self.assertEqual(
            default_engine.decide(override_context).strategy,
            DecisionStrategy.CLARIFY,
        )

        # Existing context (prior history or attached docs) resolves ambiguity.
        with_history = DecisionContext(
            message="do it",
            route=self._route(),
            plan=empty_plan,
            available_tools=["calculator"],
            has_prior_history=True,
        )
        self.assertNotEqual(
            clarify_engine.decide(with_history).strategy,
            DecisionStrategy.CLARIFY,
        )

    def test_decision_engine_reviews_outcomes_and_fallbacks(self):
        engine = AutonomousDecisionEngine()
        context = DecisionContext(
            message="What is six times seven?",
            route=self._route(),
            plan=ExecutionPlan(intent="general", steps=[]),
            available_tools=["calculator"],
        )
        decision = engine.decide(context)
        self.assertEqual(decision.strategy, DecisionStrategy.MODEL_TOOLS)

        success = StepOutcome(
            step=PlanStep(
                id="s1", tool="calculator", arguments={"expression": "6 * 7"}
            ),
            status="success",
            result={"result": 42},
        )
        failed = StepOutcome(
            step=PlanStep(
                id="s2", tool="file_read", arguments={"file_path": "x.txt"}
            ),
            status="failed",
            error="not found",
        )

        answer_review = engine.review_outcomes(
            context, decision, [success]
        )
        self.assertEqual(answer_review.action, OutcomeAction.ANSWER)
        self.assertEqual(answer_review.successful_steps, 1)

        partial_review = engine.review_outcomes(
            context, decision, [success, failed]
        )
        self.assertEqual(
            partial_review.action, OutcomeAction.ANSWER_WITH_LIMITATIONS
        )
        self.assertEqual(partial_review.failed_steps, 1)

        default_failed_review = engine.review_outcomes(
            context, decision, [failed]
        )
        self.assertEqual(
            default_failed_review.action,
            OutcomeAction.ANSWER_WITH_LIMITATIONS,
        )

        fallback_engine = AutonomousDecisionEngine(
            AutonomyPolicy(allow_fallback_after_failure=True)
        )
        fallback_review = fallback_engine.review_outcomes(
            context, decision, [failed]
        )
        self.assertEqual(fallback_review.action, OutcomeAction.FALLBACK)
        self.assertEqual(
            fallback_review.fallback_strategy,
            DecisionStrategy.DIRECT_ANSWER,
        )
        self.assertEqual(
            fallback_review.to_dict()["action"], "fallback"
        )

    def test_orchestrator_uses_decision_engine_for_direct_and_clarify(self):
        runtime = FakeRuntime(answers=["Hello there!"])
        orchestrator = AgentOrchestrator(runtime=runtime)
        payload = orchestrator.run(
            user=self.user,
            conversation_id=self.conversation.id,
            message="hello",
            requested_model="agent",
        )
        self.assertEqual(payload["decision"]["strategy"], "direct_answer")
        self.assertEqual(payload["answer"], "Hello there!")
        self.assertEqual(runtime.answer_calls[0]["prompt"], "hello")
        self.assertEqual(payload["tool_calls"], [])
        self.assertIn("decision", payload)

        # Explicit "without tools" suppresses deterministic execution.
        runtime2 = FakeRuntime(answers=["Four."])
        payload2 = AgentOrchestrator(runtime=runtime2).run(
            user=self.user,
            conversation_id=self.conversation.id,
            message="calculate 2 + 2 without tools",
            requested_model="agent",
        )
        self.assertEqual(payload2["decision"]["strategy"], "direct_answer")
        self.assertEqual(payload2["tools"], [])
        self.assertEqual(
            ToolExecution.query.filter_by(tool_name="calculator").count(), 0
        )

        clarify_conversation = self._new_conversation("Clarify")
        clarify_engine = AutonomousDecisionEngine(
            AutonomyPolicy(clarify_on_ambiguity=True)
        )
        runtime3 = FakeRuntime()
        orchestrator3 = AgentOrchestrator(
            runtime=runtime3, decision_engine=clarify_engine
        )
        events = list(
            orchestrator3.stream(
                user=self.user,
                conversation_id=clarify_conversation.id,
                message="do it",
                requested_model="agent",
            )
        )
        decision_event = next(
            payload for name, payload in events if name == "decision"
        )
        self.assertEqual(decision_event["strategy"], "clarify")
        done = events[-1][1]
        self.assertIn("clarify", done["assistant_message"]["content"].lower())
        self.assertEqual(runtime3.answer_calls, [])
        self.assertEqual(runtime3.generate_calls, [])

    def test_invalid_mode_and_missing_auth_rejected(self):
        response = self.client.post(
            "/api/chat",
            headers=self._auth_headers(),
            json={
                "conversation_id": self.conversation.id,
                "message": "hi",
                "mode": "not-a-mode",
            },
        )
        self.assertEqual(response.status_code, 400)

        response = self.client.post(
            "/api/chat",
            json={
                "conversation_id": self.conversation.id,
                "message": "hi",
                "mode": "agent",
            },
        )
        self.assertEqual(response.status_code, 401)


if __name__ == "__main__":
    unittest.main()
