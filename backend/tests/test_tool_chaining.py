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
)
from app.agents.executor import PlanExecutor  # noqa: E402
from app.agents.orchestrator import AgentOrchestrator  # noqa: E402
from app.agents.planner import AgentPlanner  # noqa: E402
from app.agents.provider_runtime import RouteDecision  # noqa: E402
from app.agents.tool_chain import (  # noqa: E402
    ChainResolutionError,
    apply_chain_dependencies,
    build_chain_context,
    build_chain_links,
    build_chain_summary,
    extract_references,
    parse_reference_expression,
    resolve_arguments,
    resolve_arguments_with_metadata,
    validate_chain_plan,
)
from app.extensions import db  # noqa: E402
from app.models import (  # noqa: E402
    Conversation,
    ToolExecution,
    User,
)
from app.services.ai_function_calling import (  # noqa: E402
    AIFunctionCaller,
    build_tool_system_prompt,
)


class FakeToolService:
    """Scriptable ToolExecutionService double."""

    def __init__(self, outcomes=None):
        self.outcomes = list(outcomes or [])
        self.calls = []

    def execute(
        self, *, user_id, tool_name, arguments, conversation_id=None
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
        return {"execution_id": len(self.calls), **outcome}


class FakeRuntime:
    """Deterministic provider runtime for integration tests."""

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
        answer = self.answers.pop(0) if self.answers else "Final answer."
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


class ToolChainUnitTests(unittest.TestCase):
    def test_reference_parsing_extraction_and_resolution(self):
        reference = parse_reference_expression(
            "step_1.result.results[0].title"
        )
        self.assertIsNotNone(reference)
        self.assertEqual(reference.step_id, "step_1")
        self.assertEqual(
            reference.path, ["result", "results", "0", "title"]
        )
        self.assertIsNone(parse_reference_expression("step_1..bad"))
        self.assertEqual(
            len(
                extract_references(
                    {
                        "a": "{{step_1.result.result}}",
                        "b": "value {{step_1.result.result}}!",
                    }
                )
            ),
            1,
        )

        context = build_chain_context(
            [
                {
                    "step_id": "s1",
                    "name": "calculator",
                    "status": "success",
                    "result": {
                        "result": 4,
                        "meta": {"tags": ["a", "b"]},
                    },
                },
                {
                    "step_id": "s2",
                    "name": "file_read",
                    "status": "success",
                    "result": {"content": "hello"},
                },
            ]
        )
        # A full reference preserves the referenced value's type.
        self.assertEqual(resolve_arguments("{{s1.result.result}}", context), 4)
        self.assertEqual(
            resolve_arguments("{{s1.result.meta.tags.1}}", context), "b"
        )
        # Embedded references are stringified in place.
        self.assertEqual(
            resolve_arguments("title {{s1.result.result}}", context),
            "title 4",
        )
        # ``last`` aliases the most recently executed step.
        self.assertEqual(
            resolve_arguments("{{last.result.content}}", context), "hello"
        )
        # Metadata keys remain accessible.
        self.assertEqual(resolve_arguments("{{s1.status}}", context), "success")

        resolution = resolve_arguments_with_metadata(
            {"expression": "{{s1.result.result}} * 2"}, context
        )
        self.assertEqual(
            resolution.arguments, {"expression": "4 * 2"}
        )
        self.assertEqual(
            resolution.resolved_references[0]["argument_path"], "expression"
        )
        self.assertEqual(
            resolution.resolved_references[0]["step_id"], "s1"
        )

    def test_resolution_rejects_failed_unknown_missing_and_malformed(self):
        context = build_chain_context(
            [
                {
                    "step_id": "s1",
                    "name": "file_read",
                    "status": "failed",
                    "error": "file not found",
                }
            ]
        )
        with self.assertRaises(ChainResolutionError):
            resolve_arguments("{{s1.result.content}}", context)
        with self.assertRaises(ChainResolutionError):
            resolve_arguments("{{s1.result}}", context)
        # Error metadata is still inspectable for diagnostics.
        self.assertEqual(
            resolve_arguments("{{s1.error}}", context), "file not found"
        )
        with self.assertRaises(ChainResolutionError):
            resolve_arguments("{{unknown.result}}", context)
        with self.assertRaises(ChainResolutionError):
            resolve_arguments("{{s1.example.bad}}", context)

        success_context = build_chain_context(
            [
                {
                    "step_id": "s1",
                    "name": "calculator",
                    "status": "success",
                    "result": {"result": 4},
                }
            ]
        )
        with self.assertRaises(ChainResolutionError):
            resolve_arguments("{{s1.result.missing}}", success_context)
        with self.assertRaises(ChainResolutionError):
            resolve_arguments("{{s1..bad}}", success_context)

    def test_chain_plan_validation_dependencies_and_summary(self):
        plan = ExecutionPlan(
            plan_id="plan_chain",
            steps=[
                PlanStep(
                    id="first",
                    tool="calculator",
                    arguments={"expression": "2 + 2"},
                ),
                PlanStep(
                    id="second",
                    tool="calculator",
                    arguments={"expression": "{{first.result.result}} * 3"},
                ),
            ],
        )
        validation = validate_chain_plan(plan)
        self.assertTrue(validation.is_valid)
        self.assertEqual(validation.chained_steps, 1)
        self.assertEqual(len(validation.links), 1)
        self.assertEqual(validation.links[0].from_step, "first")
        self.assertEqual(validation.links[0].to_step, "second")

        # References automatically become dependencies.
        self.assertEqual(plan.steps[1].depends_on, [])
        applied = apply_chain_dependencies(plan)
        self.assertEqual(applied.steps[1].depends_on, ["first"])

        summary = build_chain_summary(
            plan.plan_id, build_chain_links(plan)
        )
        self.assertTrue(summary["chained"])
        self.assertEqual(summary["link_count"], 1)
        self.assertEqual(summary["depth"], 1)
        self.assertEqual(summary["chained_steps"], ["second"])

        bad_plan = ExecutionPlan(
            steps=[
                PlanStep(
                    id="a",
                    tool="calculator",
                    arguments={"expression": "{{ghost.result.result}} + 1"},
                ),
                PlanStep(
                    id="b",
                    tool="calculator",
                    arguments={"expression": "{{b.result.result}} + 1"},
                ),
            ]
        )
        bad_validation = validate_chain_plan(bad_plan)
        self.assertFalse(bad_validation.is_valid)
        self.assertTrue(
            any("unknown step" in error for error in bad_validation.errors)
        )
        self.assertTrue(
            any("cannot reference its own" in error for error in bad_validation.errors)
        )

        malformed_plan = ExecutionPlan(
            steps=[
                PlanStep(
                    id="a",
                    tool="calculator",
                    arguments={"expression": "{{a..bad}} + 1"},
                )
            ]
        )
        malformed_validation = validate_chain_plan(malformed_plan)
        self.assertFalse(malformed_validation.is_valid)
        self.assertTrue(
            any(
                "malformed output reference" in error
                for error in malformed_validation.errors
            )
        )


class PlannerChainingTests(unittest.TestCase):
    def test_deterministic_chain_rewrites_expression_and_adds_dependency(self):
        planner = AgentPlanner()
        plan = planner.plan("calculate 2 + 2 then multiply the result by 3")
        self.assertEqual(plan.tool_names, ["calculator", "calculator"])
        self.assertEqual(plan.steps[0].arguments, {"expression": "2 + 2"})
        self.assertEqual(
            plan.steps[1].arguments,
            {"expression": "{{step_1.result.result}} * 3"},
        )
        self.assertEqual(plan.steps[1].depends_on, ["step_1"])
        validation = validate_chain_plan(plan)
        self.assertTrue(validation.is_valid)

        subtract = planner.plan(
            "calculate 6 * 7 then subtract 2 from the result"
        )
        self.assertEqual(
            subtract.steps[1].arguments,
            {"expression": "{{step_1.result.result}} - 2"},
        )

        # Plain "and" clauses still chain when they read the prior result.
        and_plan = planner.plan(
            "calculate 2 + 2 and multiply the result by 3"
        )
        self.assertEqual(len(and_plan.steps), 2)
        self.assertEqual(
            and_plan.steps[1].arguments,
            {"expression": "{{step_1.result.result}} * 3"},
        )
        self.assertEqual(and_plan.steps[1].depends_on, ["step_1"])

    def test_deterministic_chaining_can_be_disabled(self):
        planner = AgentPlanner(enable_chaining=False)
        plan = planner.plan("calculate 2 + 2 then multiply the result by 3")
        self.assertEqual(len(plan.steps), 1)
        self.assertNotIn("{{", str(plan.to_dict()))

    def test_model_plan_references_rewritten_and_validated(self):
        planner = AgentPlanner()
        plan = planner.plan_from_model(
            {
                "intent": "chained_math",
                "steps": [
                    {
                        "id": "first",
                        "tool": "calculator",
                        "arguments": {"expression": "6 * 7"},
                    },
                    {
                        "id": "second",
                        "tool": "calculator",
                        "arguments": {
                            "expression": "{{first.result.result}} * 2"
                        },
                    },
                ],
            },
            available_tools=["calculator"],
        )
        self.assertEqual([step.id for step in plan.steps], ["first", "second"])
        self.assertEqual(
            plan.steps[1].arguments,
            {"expression": "{{first.result.result}} * 2"},
        )
        self.assertEqual(plan.steps[1].depends_on, ["first"])
        self.assertEqual(planner.last_validation_errors, [])

        # Positional step_N aliases resolve even when the model chose custom ids.
        positional = planner.plan_from_model(
            {
                "steps": [
                    {
                        "id": "first",
                        "tool": "calculator",
                        "arguments": {"expression": "6 * 7"},
                    },
                    {
                        "id": "second",
                        "tool": "calculator",
                        "arguments": {
                            "expression": "{{step_1.result.result}} + 8"
                        },
                    },
                ]
            },
            available_tools=["calculator"],
        )
        self.assertEqual(
            positional.steps[1].arguments,
            {"expression": "{{first.result.result}} + 8"},
        )
        self.assertEqual(positional.steps[1].depends_on, ["first"])

        unknown = planner.plan_from_model(
            {
                "steps": [
                    {
                        "id": "a",
                        "tool": "calculator",
                        "arguments": {"expression": "2 + 2"},
                    },
                    {
                        "id": "b",
                        "tool": "calculator",
                        "arguments": {
                            "expression": "{{ghost.result.result}} + 1"
                        },
                    },
                ]
            },
            available_tools=["calculator"],
        )
        self.assertEqual([step.id for step in unknown.steps], ["a"])
        self.assertTrue(
            any("ghost" in error for error in planner.last_validation_errors)
        )

        disabled = AgentPlanner(enable_chaining=False)
        rejected = disabled.plan_from_model(
            {
                "steps": [
                    {
                        "id": "a",
                        "tool": "calculator",
                        "arguments": {"expression": "2 + 2"},
                    },
                    {
                        "id": "b",
                        "tool": "calculator",
                        "arguments": {
                            "expression": "{{a.result.result}} + 1"
                        },
                    },
                ]
            },
            available_tools=["calculator"],
        )
        self.assertEqual([step.id for step in rejected.steps], ["a"])
        self.assertTrue(
            any(
                "chaining references are disabled" in error
                for error in disabled.last_validation_errors
            )
        )


class ExecutorChainingTests(unittest.TestCase):
    def test_executor_resolves_references_and_orders_implicit_dependency(self):
        service = FakeToolService(
            [
                {"success": True, "result": {"result": 10}},
                {"success": True, "result": {"result": 50}},
            ]
        )
        events = []
        plan = ExecutionPlan(
            plan_id="plan_chain",
            steps=[
                PlanStep(
                    id="twice",
                    tool="calculator",
                    arguments={"expression": "{{first.result.result}} * 5"},
                ),
                PlanStep(
                    id="first",
                    tool="calculator",
                    arguments={"expression": "5 + 5"},
                ),
            ],
        )
        outcomes = PlanExecutor(tool_service=service).execute(
            plan,
            user_id=1,
            emit=lambda name, payload: events.append((name, payload)),
        )
        self.assertEqual([out.step.id for out in outcomes], ["first", "twice"])
        self.assertEqual([out.status for out in outcomes], ["success", "success"])
        self.assertEqual(
            [call["arguments"] for call in service.calls],
            [{"expression": "5 + 5"}, {"expression": "10 * 5"}],
        )
        self.assertEqual(
            outcomes[1].resolved_arguments, {"expression": "10 * 5"}
        )
        tool_call = outcomes[1].to_tool_call()
        self.assertEqual(tool_call["arguments"], {"expression": "10 * 5"})
        self.assertEqual(
            tool_call["template_arguments"],
            {"expression": "{{first.result.result}} * 5"},
        )
        self.assertEqual(tool_call["chain"]["reference_count"], 1)

        chain_events = [
            payload for name, payload in events if name == "chain_resolved"
        ]
        self.assertEqual(len(chain_events), 1)
        self.assertEqual(chain_events[0]["step_id"], "twice")
        self.assertEqual(
            chain_events[0]["links"][0]["from_step"], "first"
        )
        self.assertEqual(
            chain_events[0]["links"][0]["path"], "result.result"
        )

    def test_executor_chain_resolution_failure_does_not_execute(self):
        service = FakeToolService(
            [{"success": True, "result": {"result": 10}}]
        )
        events = []
        plan = ExecutionPlan(
            steps=[
                PlanStep(
                    id="first",
                    tool="calculator",
                    arguments={"expression": "5 + 5"},
                ),
                PlanStep(
                    id="second",
                    tool="calculator",
                    arguments={
                        "expression": "{{first.result.missing}} + 1"
                    },
                ),
            ],
        )
        outcomes = PlanExecutor(tool_service=service).execute(
            plan,
            user_id=1,
            emit=lambda name, payload: events.append((name, payload)),
        )
        self.assertEqual([out.status for out in outcomes], ["success", "failed"])
        self.assertEqual(len(service.calls), 1)
        self.assertIsNone(outcomes[1].execution_id)
        self.assertIn("Tool chain resolution failed", outcomes[1].error)
        names = [name for name, _ in events]
        self.assertIn("chain_error", names)
        chain_error = next(
            payload for name, payload in events if name == "chain_error"
        )
        self.assertEqual(chain_error["stage"], "resolution")
        self.assertIn("missing", chain_error["message"])

    def test_resolved_arguments_are_revalidated_against_registry(self):
        service = FakeToolService(
            [
                {
                    "success": True,
                    "result": {"content": "../../etc/passwd"},
                }
            ]
        )
        events = []
        plan = ExecutionPlan(
            steps=[
                PlanStep(
                    id="read",
                    tool="file_read",
                    arguments={"file_path": "notes.txt"},
                ),
                PlanStep(
                    id="escape",
                    tool="file_read",
                    arguments={
                        "file_path": "{{read.result.content}}"
                    },
                ),
            ],
        )
        outcomes = PlanExecutor(tool_service=service).execute(
            plan,
            user_id=1,
            emit=lambda name, payload: events.append((name, payload)),
        )
        self.assertEqual([out.status for out in outcomes], ["success", "failed"])
        self.assertEqual(len(service.calls), 1)
        self.assertEqual(
            outcomes[1].resolved_arguments,
            {"file_path": "../../etc/passwd"},
        )
        chain_error = next(
            payload for name, payload in events if name == "chain_error"
        )
        self.assertEqual(chain_error["stage"], "validation")
        self.assertIn("inside uploads", chain_error["message"])

    def test_chaining_disabled_rejects_reference_without_execution(self):
        service = FakeToolService()
        events = []
        plan = ExecutionPlan(
            steps=[
                PlanStep(
                    id="second",
                    tool="calculator",
                    arguments={"expression": "{{first.result.result}} + 1"},
                )
            ]
        )
        outcomes = PlanExecutor(
            tool_service=service, enable_chaining=False
        ).execute(
            plan,
            user_id=1,
            emit=lambda name, payload: events.append((name, payload)),
        )
        self.assertEqual([out.status for out in outcomes], ["failed"])
        self.assertEqual(service.calls, [])
        chain_error = next(
            payload for name, payload in events if name == "chain_error"
        )
        self.assertEqual(chain_error["stage"], "disabled")


class LoopChainingTests(unittest.TestCase):
    def test_loop_runs_chained_plan_and_exposes_chain_metadata(self):
        planner = AgentPlanner()
        plan = planner.plan("calculate 2 + 2 then multiply the result by 3")
        service = FakeToolService(
            [
                {"success": True, "result": {"result": 4}},
                {"success": True, "result": {"result": 12}},
            ]
        )
        events = []
        result = AgentExecutionLoop(
            executor=PlanExecutor(tool_service=service),
            planner=planner,
            config=ExecutionLoopConfig(max_iterations=3, max_tool_calls=5),
        ).run(
            plan,
            user_id=1,
            message="calculate 2 + 2 then multiply the result by 3",
            emit=lambda name, payload: events.append((name, payload)),
        )
        self.assertEqual(result.status, LoopStatus.COMPLETED)
        self.assertEqual(
            [out.status for out in result.outcomes], ["success", "success"]
        )
        self.assertEqual(
            [call["arguments"] for call in service.calls],
            [{"expression": "2 + 2"}, {"expression": "4 * 3"}],
        )
        loop_start = next(
            payload for name, payload in events if name == "loop_start"
        )
        self.assertTrue(loop_start["chain"]["chained"])
        self.assertEqual(loop_start["chain"]["link_count"], 1)
        loop_end = events[-1][1]
        self.assertEqual(loop_end["chain"]["link_count"], 1)
        self.assertTrue(
            any(name == "chain_resolved" for name, _ in events)
        )
        self.assertEqual(
            result.tool_calls[1]["template_arguments"],
            {"expression": "{{step_1.result.result}} * 3"},
        )

    def test_loop_replan_can_chain_from_prior_iteration_outcome(self):
        service = FakeToolService(
            [
                {"success": True, "result": {"result": 8}},
                {"success": True, "result": {"result": 9}},
            ]
        )
        reflection_calls = {"n": 0}

        def reflector(outcomes, message):
            reflection_calls["n"] += 1
            if reflection_calls["n"] == 1:
                return Reflection(verdict="replan", reason="continue chaining")
            return Reflection(verdict="complete", reason="done")

        def replanner(request):
            return ExecutionPlan(
                plan_id="plan_followup",
                steps=[
                    PlanStep(
                        id="next",
                        tool="calculator",
                        arguments={
                            "expression": "{{first.result.result}} + 1"
                        },
                        depends_on=["first"],
                    )
                ],
            )

        result = AgentExecutionLoop(
            executor=PlanExecutor(tool_service=service),
            planner=AgentPlanner(),
            max_iterations=3,
            max_tool_calls=5,
            max_replans=1,
        ).run(
            ExecutionPlan(
                plan_id="plan_initial",
                steps=[
                    PlanStep(
                        id="first",
                        tool="calculator",
                        arguments={"expression": "4 + 4"},
                    )
                ],
            ),
            user_id=1,
            message="chain across iterations",
            reflector=reflector,
            replanner=replanner,
        )
        self.assertEqual(result.status, LoopStatus.COMPLETED)
        self.assertEqual(result.replans, 1)
        self.assertEqual(
            [out.status for out in result.outcomes], ["success", "success"]
        )
        self.assertEqual(
            service.calls[1]["arguments"], {"expression": "8 + 1"}
        )


class ChainingIntegrationTestCase(unittest.TestCase):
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
            title="Tool Chaining Test",
            memory_enabled=True,
        )
        db.session.add(self.conversation)
        db.session.commit()

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        self.ctx.pop()
        self.temp_dir.cleanup()

    def test_orchestrator_deterministic_chained_calculation(self):
        runtime = FakeRuntime(answers=["The answer is 12."])
        orchestrator = AgentOrchestrator(runtime=runtime)
        events = list(
            orchestrator.stream(
                user=self.user,
                conversation_id=self.conversation.id,
                message="calculate 2 + 2 then multiply the result by 3",
                requested_model="agent",
            )
        )
        names = [name for name, _ in events]
        self.assertIn("chain_resolved", names)
        plan_event = next(
            payload for name, payload in events if name == "plan"
        )
        self.assertTrue(plan_event["chain"]["chained"])
        self.assertEqual(plan_event["chain"]["link_count"], 1)

        done = events[-1][1]
        self.assertEqual(
            [call["name"] for call in done["tool_calls"]],
            ["calculator", "calculator"],
        )
        self.assertEqual(
            [call["arguments"] for call in done["tool_calls"]],
            [
                {"expression": "2 + 2"},
                {"expression": "4 * 3"},
            ],
        )
        self.assertEqual(
            done["tool_calls"][1]["template_arguments"],
            {"expression": "{{step_1.result.result}} * 3"},
        )
        self.assertTrue(done["tool_chain"]["chained"])
        self.assertEqual(done["tool_chain"]["link_count"], 1)
        self.assertEqual(done["tool_chain"]["depth"], 1)
        self.assertEqual(done["execution_loop"]["chain"], done["tool_chain"])
        self.assertEqual(done["observations"]["count"], 2)
        self.assertIn("12", runtime.answer_calls[0]["prompt"])

        executions = ToolExecution.query.order_by(ToolExecution.id).all()
        self.assertEqual(len(executions), 2)
        self.assertEqual(executions[1].arguments, {"expression": "4 * 3"})

    def test_orchestrator_model_driven_chaining_uses_last_alias(self):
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
                        '"arguments": {"expression": '
                        '"{{last.result.result}} + 8"}}</TOOL_CALL>'
                    )
                },
                {"content": "The answer is 50."},
            ],
            stream_text="The answer is 50.",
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
        self.assertIn("chain_resolved", names)
        chain_event = next(
            payload for name, payload in events if name == "chain_resolved"
        )
        self.assertEqual(chain_event["step_id"], "step_2")
        self.assertEqual(chain_event["links"][0]["from_step"], "step_1")
        self.assertEqual(chain_event["links"][0]["to_step"], "step_2")

        done = events[-1][1]
        self.assertEqual(
            [call["arguments"] for call in done["tool_calls"]],
            [
                {"expression": "6 * 7"},
                {"expression": "42 + 8"},
            ],
        )
        self.assertEqual(
            done["tool_calls"][1]["template_arguments"],
            {"expression": "{{last.result.result}} + 8"},
        )
        self.assertIn("chain", done["tool_calls"][1])
        self.assertTrue(done["tool_chain"]["chained"])
        self.assertEqual(done["tool_chain"]["link_count"], 1)
        self.assertEqual(done["execution_loop"]["chain"], done["tool_chain"])
        self.assertEqual(done["observations"]["count"], 2)
        self.assertEqual(
            {fact for fact in done["observations"]["facts"]} >= {"42", "50"},
            True,
        )
        self.assertIn(
            "{{step_1.result.result}}",
            runtime.generate_calls[0][0]["content"],
        )

    def test_ai_function_caller_chain_error_recovers_without_executing_bad_call(self):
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
                        '"arguments": {"expression": '
                        '"{{step_1.result.missing}} + 1"}}</TOOL_CALL>'
                    )
                },
                {"content": "The answer is 42."},
            ],
            stream_text="The answer is 42.",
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
            messages=[
                {"role": "system", "content": "You are a helpful assistant."},
                {"role": "user", "content": "calculate 6 * 7"},
            ],
            model="fake-local-model",
            user_id=self.user.id,
            conversation_id=self.conversation.id,
            emit=lambda name, payload: events.append((name, payload)),
        )
        self.assertTrue(result["success"])
        self.assertEqual(len(result["tool_calls"]), 1)
        self.assertEqual(ToolExecution.query.count(), 1)
        chain_errors = [
            payload for name, payload in events if name == "chain_error"
        ]
        self.assertEqual(len(chain_errors), 1)
        self.assertEqual(chain_errors[0]["stage"], "resolution")
        self.assertIn("missing", chain_errors[0]["message"])
        self.assertFalse(result["tool_chain"]["chained"])
        # The model receives feedback about the rejected chain call.
        last_generate_messages = runtime.generate_calls[-1]
        self.assertTrue(
            any(
                "Tool chain resolution failed" in item.get("content", "")
                for item in last_generate_messages
            )
        )

    def test_ai_function_caller_revalidates_resolved_arguments_before_execution(self):
        runtime = FakeRuntime(
            message_responses=[
                {
                    "content": (
                        '<TOOL_CALL>{"name": "current_time", '
                        '"arguments": {}}</TOOL_CALL>'
                    )
                },
                {
                    "content": (
                        '<TOOL_CALL>{"name": "calculator", '
                        '"arguments": {"expression": '
                        '"{{step_1.result.utc_time}} + 1"}}</TOOL_CALL>'
                    )
                },
                {"content": "The time is available."},
            ],
            stream_text="The time is available.",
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
            messages=[
                {"role": "system", "content": "You are a helpful assistant."},
                {"role": "user", "content": "what time is it? add one"},
            ],
            model="fake-local-model",
            user_id=self.user.id,
            conversation_id=self.conversation.id,
            emit=lambda name, payload: events.append((name, payload)),
        )
        self.assertTrue(result["success"])
        self.assertEqual(len(result["tool_calls"]), 1)
        self.assertEqual(ToolExecution.query.count(), 1)
        chain_error = next(
            payload for name, payload in events if name == "chain_error"
        )
        self.assertEqual(chain_error["stage"], "validation")
        self.assertIn("calculator", chain_error["message"])

    def test_ai_function_caller_chaining_disabled_rejects_reference(self):
        runtime = FakeRuntime(
            message_responses=[
                {
                    "content": (
                        '<TOOL_CALL>{"name": "calculator", '
                        '"arguments": {"expression": "2 + 2"}}</TOOL_CALL>'
                    )
                },
                {
                    "content": (
                        '<TOOL_CALL>{"name": "calculator", '
                        '"arguments": {"expression": '
                        '"{{step_1.result.result}} * 2"}}</TOOL_CALL>'
                    )
                },
                {"content": "The answer is 4."},
            ],
            stream_text="The answer is 4.",
        )
        events = []
        caller = AIFunctionCaller(
            generate_fn=lambda msgs, mdl: runtime.generate_messages(
                msgs, provider="ollama", model=mdl
            ),
            stream_fn=lambda msgs, mdl: runtime.stream_messages(
                msgs, provider="ollama", model=mdl
            ),
            enable_chaining=False,
        )
        result = caller.run(
            messages=[
                {"role": "system", "content": "You are a helpful assistant."},
                {"role": "user", "content": "calculate 2 + 2"},
            ],
            model="fake-local-model",
            user_id=self.user.id,
            conversation_id=self.conversation.id,
            emit=lambda name, payload: events.append((name, payload)),
        )
        self.assertTrue(result["success"])
        self.assertEqual(len(result["tool_calls"]), 1)
        self.assertEqual(ToolExecution.query.count(), 1)
        chain_error = next(
            payload for name, payload in events if name == "chain_error"
        )
        self.assertEqual(chain_error["stage"], "disabled")

    def test_chaining_disabled_by_config(self):
        self.app.config["AGENT_TOOL_CHAINING_ENABLED"] = False
        runtime = FakeRuntime(answers=["The answer is 4."])
        orchestrator = AgentOrchestrator(runtime=runtime)
        self.assertFalse(orchestrator.tool_chaining_enabled)
        events = list(
            orchestrator.stream(
                user=self.user,
                conversation_id=self.conversation.id,
                message="calculate 2 + 2 then multiply the result by 3",
                requested_model="agent",
            )
        )
        done = events[-1][1]
        self.assertEqual(len(done["tool_calls"]), 1)
        self.assertFalse(done["tool_chain"]["chained"])
        self.assertNotIn(
            "chain_resolved", [name for name, _ in events]
        )

    def test_prompt_includes_chaining_guidance_when_enabled(self):
        prompt = build_tool_system_prompt(enable_chaining=True)
        self.assertIn("Multi-step chaining", prompt)
        self.assertIn("{{step_1.result.result}}", prompt)
        disabled_prompt = build_tool_system_prompt(enable_chaining=False)
        self.assertNotIn("Multi-step chaining", disabled_prompt)


if __name__ == "__main__":
    unittest.main()
