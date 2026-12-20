import json
import os
import sys
import tempfile
import unittest

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from config import Config  # noqa: E402

Config.SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
Config.JWT_SECRET_KEY = "test-jwt-secret-key-for-unit-tests"
Config.SECRET_KEY = "test-secret-key"

from app import create_app  # noqa: E402
from app.agents.contracts import (  # noqa: E402
    ExecutionPlan,
    PlanStep,
    Reflection,
    StepOutcome,
)
from app.agents.execution_loop import (  # noqa: E402
    AgentExecutionLoop,
    ExecutionLoopConfig,
    LoopStatus,
    ReplanRequest,
)
from app.agents.executor import PlanExecutor  # noqa: E402
from app.agents.orchestrator import AgentOrchestrator  # noqa: E402
from app.agents.planner import AgentPlanner  # noqa: E402
from app.agents.provider_runtime import RouteDecision  # noqa: E402
from app.extensions import db  # noqa: E402
from app.models import (  # noqa: E402
    Conversation,
    DocumentSession,
    ToolExecution,
    UploadedFile,
    User,
)
from app.services.ai_function_calling import AIFunctionCaller  # noqa: E402


class FakeToolService:
    """Scriptable ToolExecutionService double for loop tests."""

    def __init__(self, outcomes=None):
        self.outcomes = list(outcomes or [])
        self.calls = []

    def execute(
        self,
        *,
        user_id,
        tool_name,
        arguments,
        conversation_id=None,
    ):
        self.calls.append(
            {
                "user_id": user_id,
                "tool_name": tool_name,
                "arguments": arguments,
                "conversation_id": conversation_id,
            }
        )
        if self.outcomes:
            outcome = self.outcomes.pop(0)
            if callable(outcome):
                outcome = outcome(tool_name, arguments)
        else:
            outcome = {"success": True, "result": {"result": 42}}
        return {
            "execution_id": len(self.calls),
            **outcome,
        }


class FakeRuntime:
    """Deterministic provider runtime for orchestrator tests."""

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
        self.answer_calls.append({"prompt": prompt})
        answer = (
            self.answers.pop(0) if self.answers else "Final answer."
        )
        return {
            "answer": answer,
            "provider": "ollama",
            "model": "fake-local-model",
            "sources": [],
            "grounded": False,
            "classification": {"intent": "agent", "provider": "ollama"},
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


def _plan(*steps, plan_id="plan_test", intent="multi_step"):
    return ExecutionPlan(
        plan_id=plan_id,
        intent=intent,
        reasoning="test plan",
        source="rule",
        steps=list(steps),
    )


def _step(step_id, tool, arguments, **kwargs):
    return PlanStep(
        id=step_id,
        tool=tool,
        arguments=arguments,
        **kwargs,
    )


class ExecutionLoopTestCase(unittest.TestCase):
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
            title="Execution Loop Test",
            memory_enabled=True,
        )
        db.session.add(self.conversation)
        db.session.commit()

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        self.ctx.pop()
        self.temp_dir.cleanup()

    def _add_document(self, original_filename, stored_filename, content=None):
        uploaded = UploadedFile(
            user_id=self.user.id,
            conversation_id=self.conversation.id,
            original_filename=original_filename,
            stored_filename=stored_filename,
            mime_type="text/plain",
            file_extension=".txt",
            size_bytes=len((content or "").encode()),
            storage_path=os.path.join(
                self.temp_dir.name, str(self.user.id), stored_filename
            ),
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

    # -- standalone loop --------------------------------------------------
    def test_loop_runs_plan_records_iteration_and_emits_events(self):
        events = []
        service = FakeToolService(
            outcomes=[{"success": True, "result": {"result": 4}}]
        )
        loop = AgentExecutionLoop(
            executor=PlanExecutor(tool_service=service),
            planner=AgentPlanner(),
            config=ExecutionLoopConfig(
                max_iterations=3, max_tool_calls=5, max_replans=1
            ),
        )
        result = loop.run(
            _plan(_step("s1", "calculator", {"expression": "2 + 2"})),
            user_id=self.user.id,
            conversation_id=self.conversation.id,
            message="calculate 2 + 2",
            emit=lambda name, payload: events.append((name, payload)),
        )
        self.assertEqual(result.status, LoopStatus.COMPLETED)
        self.assertTrue(result.succeeded)
        self.assertEqual(result.iteration_count, 1)
        self.assertEqual(result.tool_call_count, 1)
        self.assertEqual(result.outcomes[0].status, "success")
        self.assertEqual(result.outcomes[0].result, {"result": 4})
        self.assertEqual(result.iterations[0].action, "complete")
        self.assertEqual(result.iterations[0].successful_steps, 1)
        names = [name for name, _ in events]
        self.assertIn("loop_start", names)
        self.assertIn("loop_iteration", names)
        self.assertIn("loop_end", names)
        self.assertEqual(events[0][0], "loop_start")
        self.assertEqual(events[-1][0], "loop_end")
        loop_end = events[-1][1]
        self.assertEqual(loop_end["status"], "completed")
        self.assertEqual(loop_end["iteration_count"], 1)

    def test_loop_replans_after_failed_plan_and_completes(self):
        events = []
        replies = []

        def replanner(request: ReplanRequest):
            self.assertEqual(request.iteration, 1)
            self.assertEqual(request.failed_steps, 1)
            replies.append(request)
            return _plan(
                _step("s2", "calculator", {"expression": "2 + 2"}),
                plan_id="plan_replanned",
            )

        service = FakeToolService(
            outcomes=[
                {"success": False, "error": "file not found"},
                {"success": True, "result": {"result": 4}},
            ]
        )
        loop = AgentExecutionLoop(
            executor=PlanExecutor(tool_service=service),
            planner=AgentPlanner(),
            max_iterations=4,
            max_tool_calls=5,
            max_replans=2,
        )
        result = loop.run(
            _plan(_step("s1", "file_read", {"file_path": "missing.txt"})),
            user_id=self.user.id,
            message="read missing.txt",
            emit=lambda name, payload: events.append((name, payload)),
            replanner=replanner,
        )
        self.assertEqual(result.status, LoopStatus.COMPLETED)
        self.assertEqual(result.iteration_count, 2)
        self.assertEqual(result.replans, 1)
        self.assertEqual(len(replies), 1)
        self.assertEqual(
            [outcome.status for outcome in result.outcomes],
            ["failed", "success"],
        )
        self.assertTrue(result.iterations[0].replanned)
        self.assertEqual(result.iterations[0].action, "replan")
        self.assertEqual(result.iterations[1].action, "complete")
        self.assertEqual(result.final_plan.plan_id, "plan_replanned")
        self.assertEqual(
            result.tool_calls[1]["result_summary"], "4"
        )
        names = [name for name, _ in events]
        self.assertIn("loop_replan", names)
        replan_event = next(
            payload for name, payload in events if name == "loop_replan"
        )
        self.assertEqual(replan_event["plan"]["plan_id"], "plan_replanned")
        self.assertEqual(replan_event["replan"], 1)

    def test_loop_blocks_duplicate_failed_calls_and_stalls(self):
        events = []
        service = FakeToolService(
            outcomes=[
                {"success": False, "error": "boom"},
            ]
        )

        def replanner(request: ReplanRequest):
            # Same tool+arguments under a new id is still an identical call.
            return _plan(
                _step("s_new", "calculator", {"expression": "1 / 0"}),
                plan_id="plan_duplicate",
            )

        loop = AgentExecutionLoop(
            executor=PlanExecutor(tool_service=service),
            planner=AgentPlanner(),
            max_iterations=4,
            max_tool_calls=5,
            max_replans=2,
        )
        result = loop.run(
            _plan(_step("s1", "calculator", {"expression": "1 / 0"})),
            user_id=self.user.id,
            message="calculate 1 / 0",
            emit=lambda name, payload: events.append((name, payload)),
            replanner=replanner,
        )
        self.assertEqual(result.status, LoopStatus.STALLED)
        self.assertEqual(len(service.calls), 1)
        self.assertEqual(result.iteration_count, 1)
        self.assertEqual(result.replans, 0)
        self.assertIn("new executable", result.stop_reason.lower())
        names = [name for name, _ in events]
        self.assertNotIn("loop_replan", names)

    def test_loop_respects_max_iterations(self):
        counter = {"n": 0}

        def replanner(request: ReplanRequest):
            counter["n"] += 1
            return _plan(
                _step(
                    f"s{counter['n'] + 1}",
                    "calculator",
                    {"expression": f"{counter['n']} + 1"},
                ),
                plan_id=f"plan_{counter['n']}",
            )

        service = FakeToolService()
        loop = AgentExecutionLoop(
            executor=PlanExecutor(tool_service=service),
            planner=AgentPlanner(),
            config=ExecutionLoopConfig(
                max_iterations=2,
                max_tool_calls=10,
                max_replans=5,
                stall_limit=5,
            ),
            reflector=lambda outcomes, message: Reflection(
                verdict="replan", reason="more work remains"
            ),
        )
        result = loop.run(
            _plan(_step("s0", "calculator", {"expression": "0 + 1"})),
            user_id=self.user.id,
            message="keep calculating",
            replanner=replanner,
        )
        self.assertEqual(result.status, LoopStatus.MAX_ITERATIONS)
        self.assertEqual(result.iteration_count, 2)
        self.assertEqual(result.tool_call_count, 2)
        self.assertEqual(result.replans, 1)
        self.assertEqual(len(service.calls), 2)

    def test_loop_respects_max_tool_calls_and_truncates_batch(self):
        service = FakeToolService()
        loop = AgentExecutionLoop(
            executor=PlanExecutor(tool_service=service),
            planner=AgentPlanner(),
            max_iterations=5,
            max_tool_calls=1,
            max_replans=0,
        )
        result = loop.run(
            _plan(
                _step("s1", "calculator", {"expression": "1 + 1"}),
                _step("s2", "calculator", {"expression": "2 + 2"}),
            ),
            user_id=self.user.id,
            message="calculate both",
        )
        self.assertEqual(result.status, LoopStatus.MAX_TOOL_CALLS)
        self.assertEqual(result.tool_call_count, 1)
        self.assertEqual(len(service.calls), 1)
        self.assertIn("deferred", result.stop_reason)

    def test_loop_reflection_continue_without_replanner_aborts(self):
        service = FakeToolService()
        loop = AgentExecutionLoop(
            executor=PlanExecutor(tool_service=service),
            planner=AgentPlanner(),
            reflector=lambda outcomes, message: Reflection(
                verdict="continue", reason="needs another step"
            ),
        )
        result = loop.run(
            _plan(_step("s1", "calculator", {"expression": "1 + 1"})),
            user_id=self.user.id,
            message="calculate",
        )
        self.assertEqual(result.status, LoopStatus.ABORTED)
        self.assertIn("no replanner", result.stop_reason.lower())

    def test_loop_no_progress_stops_after_stall_limit(self):
        counter = {"n": 0}

        def replanner(request: ReplanRequest):
            counter["n"] += 1
            return _plan(
                _step(
                    f"f{counter['n']}",
                    "calculator",
                    {"expression": f"{counter['n']} / 0"},
                ),
                plan_id=f"plan_fail_{counter['n']}",
            )

        service = FakeToolService(
            outcomes=[
                {"success": False, "error": "fail 1"},
                {"success": False, "error": "fail 2"},
            ]
        )
        loop = AgentExecutionLoop(
            executor=PlanExecutor(tool_service=service),
            planner=AgentPlanner(),
            config=ExecutionLoopConfig(
                max_iterations=5,
                max_tool_calls=10,
                max_replans=5,
                stall_limit=2,
            ),
        )
        result = loop.run(
            _plan(_step("f0", "calculator", {"expression": "0 / 0"})),
            user_id=self.user.id,
            message="calculate",
            replanner=replanner,
        )
        self.assertEqual(result.status, LoopStatus.STALLED)
        self.assertEqual(result.iteration_count, 2)
        self.assertEqual(result.replans, 1)
        self.assertEqual(len(service.calls), 2)

    def test_loop_cancellation_and_time_budget(self):
        service = FakeToolService()
        calls = {"checks": 0}

        def cancel():
            calls["checks"] += 1
            return calls["checks"] > 1

        loop = AgentExecutionLoop(
            executor=PlanExecutor(tool_service=service),
            planner=AgentPlanner(),
            reflector=lambda outcomes, message: Reflection(
                verdict="replan", reason="again"
            ),
        )
        result = loop.run(
            _plan(_step("s1", "calculator", {"expression": "1 + 1"})),
            user_id=self.user.id,
            message="calculate",
            cancel=cancel,
            replanner=lambda request: _plan(
                _step("s2", "calculator", {"expression": "2 + 2"}),
                plan_id="plan_2",
            ),
        )
        self.assertEqual(result.status, LoopStatus.CANCELLED)
        self.assertEqual(result.iteration_count, 1)

        loop_zero_budget = AgentExecutionLoop(
            executor=PlanExecutor(tool_service=FakeToolService()),
            planner=AgentPlanner(),
            config=ExecutionLoopConfig(time_budget_ms=0),
        )
        timed_out = loop_zero_budget.run(
            _plan(_step("s1", "calculator", {"expression": "1 + 1"})),
            user_id=self.user.id,
            message="calculate",
        )
        self.assertEqual(timed_out.status, LoopStatus.TIME_BUDGET_EXCEEDED)
        self.assertEqual(timed_out.iteration_count, 0)

    def test_loop_config_from_config_and_empty_plan(self):
        config = ExecutionLoopConfig.from_config(
            {
                "AGENT_MAX_LOOP_ITERATIONS": "3",
                "AGENT_MAX_LOOP_TOOL_CALLS": "7",
                "AGENT_MAX_REPLANS": "1",
                "AGENT_LOOP_STALL_LIMIT": "4",
                "AGENT_LOOP_TIME_BUDGET_MS": "0",
                "AGENT_LOOP_REPLAN_ON_FAILURE": "false",
            }
        )
        self.assertEqual(config.max_iterations, 3)
        self.assertEqual(config.max_tool_calls, 7)
        self.assertEqual(config.max_replans, 1)
        self.assertEqual(config.stall_limit, 4)
        self.assertIsNone(config.time_budget_ms)
        self.assertFalse(config.replan_on_failure)

        events = []
        empty = AgentExecutionLoop().run(
            ExecutionPlan(plan_id="empty", steps=[]),
            user_id=self.user.id,
            message="hello",
            emit=lambda name, payload: events.append((name, payload)),
        )
        self.assertEqual(empty.status, LoopStatus.COMPLETED)
        self.assertEqual(empty.iteration_count, 0)
        self.assertEqual([name for name, _ in events], ["loop_start", "loop_end"])

    def test_skipped_dependency_is_preserved_and_can_recover_after_replan(self):
        service = FakeToolService(
            outcomes=[
                {"success": False, "error": "read failed"},
                {"success": True, "result": {"content": "notes"}},
                {"success": True, "result": {"result": 4}},
            ]
        )
        loop = AgentExecutionLoop(
            executor=PlanExecutor(tool_service=service),
            planner=AgentPlanner(),
            max_iterations=4,
            max_tool_calls=5,
            max_replans=2,
        )
        original = _plan(
            _step("read", "file_read", {"file_path": "missing.txt"}),
            _step(
                "calc",
                "calculator",
                {"expression": "2 + 2"},
                depends_on=["read"],
            ),
        )

        def replanner(request: ReplanRequest):
            # The dependent step is retried along with a fresh read.
            return _plan(
                _step("read2", "file_read", {"file_path": "present.txt"}),
                _step(
                    "calc2",
                    "calculator",
                    {"expression": "2 + 2"},
                ),
                plan_id="plan_recovered",
            )

        result = loop.run(
            original,
            user_id=self.user.id,
            message="read then calculate",
            replanner=replanner,
        )
        # Single iteration: the executor itself emits failed + skipped; the
        # replanner recovers with two successful steps.
        self.assertEqual(result.status, LoopStatus.COMPLETED)
        self.assertEqual(result.iteration_count, 2)
        self.assertEqual(result.replans, 1)
        self.assertEqual(
            [outcome.status for outcome in result.outcomes],
            ["failed", "skipped", "success", "success"],
        )

    # -- orchestrator integration ----------------------------------------
    def test_orchestrator_exposes_execution_loop_payload_and_events(self):
        runtime = FakeRuntime(answers=["The answer is 4."])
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
        self.assertIn("loop_start", names)
        self.assertIn("loop_iteration", names)
        self.assertIn("loop_end", names)
        self.assertEqual(events[-1][0], "done")
        done = events[-1][1]
        loop_payload = done["execution_loop"]
        self.assertEqual(loop_payload["status"], "completed")
        self.assertEqual(loop_payload["iteration_count"], 1)
        self.assertEqual(loop_payload["tool_call_count"], 1)
        self.assertEqual(loop_payload["outcomes"][0]["status"], "success")

        payload = orchestrator.run(
            user=self.user,
            conversation_id=self.conversation.id,
            message="calculate 3 * 3",
            requested_model="agent",
        )
        self.assertEqual(payload["execution_loop"]["status"], "completed")
        self.assertEqual(payload["tools"], ["calculator"])

        # The loop_end event precedes the final reflection event.
        loop_end_index = names.index("loop_end")
        reflection_index = names.index("reflection")
        self.assertLess(loop_end_index, reflection_index)

    def test_orchestrator_model_planner_replans_after_failure(self):
        self._add_document("missing.txt", "missing.txt", content=None)
        runtime = FakeRuntime(
            answers=["I used the calculator instead."],
            message_responses=[
                {
                    "content": json.dumps(
                        {
                            "intent": "math",
                            "reasoning": "Read failed; compute directly.",
                            "steps": [
                                {
                                    "id": "calc",
                                    "tool": "calculator",
                                    "arguments": {"expression": "2 + 2"},
                                }
                            ],
                        }
                    ),
                    "provider": "ollama",
                    "model": "fake-local-model",
                }
            ],
        )
        orchestrator = AgentOrchestrator(
            runtime=runtime, use_model_planner=True
        )
        events = list(
            orchestrator.stream(
                user=self.user,
                conversation_id=self.conversation.id,
                message="Read missing.txt then calculate 2 + 2",
                requested_model="agent",
            )
        )
        names = [name for name, _ in events]
        self.assertIn("loop_replan", names)
        done = events[-1][1]
        loop_payload = done["execution_loop"]
        self.assertEqual(loop_payload["status"], "completed")
        self.assertEqual(loop_payload["replans"], 1)
        self.assertEqual(loop_payload["iteration_count"], 2)
        self.assertEqual(
            [call["status"] for call in done["tool_calls"]],
            ["failed", "skipped", "success"],
        )
        self.assertEqual(runtime.answer_calls[0]["prompt"].count("[Tool: calculator]"), 1)

    def test_orchestrator_model_tools_loop_telemetry_and_duplicate_guard(self):
        runtime = FakeRuntime(
            message_responses=[
                {
                    "content": (
                        '<TOOL_CALL>{"name": "calculator", '
                        '"arguments": {"expression": "6 * 7"}}</TOOL_CALL>'
                    )
                },
                {
                    "content": (
                        '<TOOL_CALL>{"name": "calculator", '
                        '"arguments": {"expression": "6 * 7"}}</TOOL_CALL>'
                    )
                },
                {"content": "The answer is 42."},
            ],
            stream_text="The answer is 42.",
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
        self.assertIn("loop_start", names)
        self.assertIn("loop_iteration", names)
        self.assertIn("loop_end", names)
        done = events[-1][1]
        self.assertEqual(done["execution_loop"]["status"], "completed")
        self.assertEqual(done["execution_loop"]["tool_call_count"], 1)
        self.assertGreaterEqual(
            done["execution_loop"]["iteration_count"], 2
        )
        self.assertEqual(
            ToolExecution.query.filter_by(tool_name="calculator").count(), 1
        )
        errors = [
            payload for name, payload in events if name == "tool_error"
        ]
        self.assertTrue(
            any("Repeated identical" in item["message"] for item in errors)
        )
        self.assertEqual(done["assistant_message"]["content"], "The answer is 42.")

    def test_ai_function_caller_duplicate_guard(self):
        runtime = FakeRuntime(
            message_responses=[
                {
                    "content": (
                        '<TOOL_CALL>{"name": "calculator", '
                        '"arguments": {"expression": "1 + 1"}}</TOOL_CALL>'
                    )
                },
                {
                    "content": (
                        '<TOOL_CALL>{"name": "calculator", '
                        '"arguments": {"expression": "1 + 1"}}</TOOL_CALL>'
                    )
                },
                {"content": "It is 2."},
            ],
            stream_text="It is 2.",
        )
        events = []
        caller = AIFunctionCaller(
            generate_fn=lambda msgs, mdl: runtime.generate_messages(
                msgs, provider="ollama", model=mdl
            ),
            stream_fn=lambda msgs, mdl: runtime.stream_messages(
                msgs, provider="ollama", model=mdl
            ),
        )
        result = caller.run(
            messages=[{"role": "user", "content": "calculate 1 + 1"}],
            model="fake-local-model",
            user_id=self.user.id,
            conversation_id=self.conversation.id,
            emit=lambda name, payload: events.append((name, payload)),
        )
        self.assertTrue(result["success"])
        self.assertEqual(result["loop_status"], "completed")
        self.assertEqual(len(result["tool_calls"]), 1)
        self.assertEqual(
            [call["name"] for call in result["tool_calls"]], ["calculator"]
        )
        self.assertEqual(
            ToolExecution.query.filter_by(tool_name="calculator").count(), 1
        )
        iteration_events = [
            payload for name, payload in events if name == "loop_iteration"
        ]
        self.assertGreaterEqual(len(iteration_events), 3)
        self.assertEqual(iteration_events[-1]["action"], "complete")


if __name__ == "__main__":
    unittest.main()
