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
from app.agents.execution_loop import AgentExecutionLoop  # noqa: E402
from app.agents.executor import PlanExecutor  # noqa: E402
from app.agents.observation import (  # noqa: E402
    Observation,
    ObservationBatch,
    ObservationEngine,
    format_observations,
)
from app.agents.orchestrator import AgentOrchestrator  # noqa: E402
from app.agents.planner import AgentPlanner  # noqa: E402
from app.agents.provider_runtime import RouteDecision  # noqa: E402
from app.agents.reflection import (  # noqa: E402
    ModelReflectionEngine,
    ReflectionAction,
    ReflectionConfig,
    ReflectionEngine,
    ReflectionVerdict,
    build_reflection_prompt,
    parse_model_reflection,
)
from app.extensions import db  # noqa: E402
from app.models import Conversation, User  # noqa: E402
from app.services.ai_function_calling import AIFunctionCaller  # noqa: E402


def outcome(step_id, tool, status="success", result=None, error=None, **kwargs):
    step = PlanStep(
        id=step_id,
        tool=tool,
        arguments=kwargs.pop("arguments", {}),
        optional=kwargs.pop("optional", False),
        depends_on=kwargs.pop("depends_on", []),
        description=kwargs.pop("description", ""),
    )
    return StepOutcome(
        step=step,
        status=status,
        result=result,
        error=error,
        execution_id=kwargs.pop("execution_id", None),
        duration_ms=kwargs.pop("duration_ms", 0),
    )


class FakeToolService:
    def __init__(self, results=None):
        self.results = list(results or [])
        self.calls = []

    def execute(self, *, user_id, tool_name, arguments, conversation_id=None):
        self.calls.append(tool_name)
        if self.results:
            result = self.results.pop(0)
        else:
            result = {"success": True, "result": {"result": 42}}
        return {"execution_id": len(self.calls), **result}


class FakeRuntime:
    def __init__(self, *, answers=None, message_responses=None, stream_text="Answer."):
        self.answers = list(answers or ["Answer."])
        self.message_responses = list(message_responses or [])
        self.stream_text = stream_text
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
        self, prompt, *, mode="local", context=None, model_override=None
    ):
        answer = self.answers.pop(0) if self.answers else "Answer."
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


class ObservationTests(unittest.TestCase):
    def test_observation_from_successful_outcome(self):
        obs = Observation.from_outcome(
            outcome(
                "s1",
                "calculator",
                result={"result": 4},
                arguments={"expression": "2 + 2"},
            )
        )
        self.assertTrue(obs.success)
        self.assertEqual(obs.status, "success")
        self.assertEqual(obs.summary, "4")
        self.assertIn("4", obs.facts)
        self.assertEqual(obs.arguments, {"expression": "2 + 2"})
        self.assertFalse(obs.retryable)
        payload = obs.to_dict()
        self.assertEqual(payload["tool_name"], "calculator")
        self.assertEqual(payload["summary"], "4")
        self.assertEqual(payload["observation_id"][:4], "obs_")

    def test_observation_from_file_and_search_results(self):
        file_obs = Observation.from_outcome(
            outcome("f1", "file_read", result={"content": "hello world"})
        )
        self.assertEqual(file_obs.summary, "hello world")
        self.assertIn("hello world", file_obs.facts)

        search_obs = Observation.from_outcome(
            outcome(
                "w1",
                "web_search",
                result={
                    "results": [
                        {"title": "First result"},
                        {"title": "Second result"},
                    ]
                },
            )
        )
        self.assertEqual(search_obs.summary, "2 item(s) returned")
        self.assertIn("2 item(s) returned", search_obs.facts)
        self.assertIn("First result", search_obs.facts)

    def test_observation_failure_classification(self):
        transient = Observation.from_outcome(
            outcome("s1", "web_search", status="failed", error="timeout after 5s")
        )
        self.assertTrue(transient.failed)
        self.assertTrue(transient.retryable)
        self.assertEqual(transient.summary, "timeout after 5s")

        permanent = Observation.from_outcome(
            outcome(
                "s2",
                "file_read",
                status="failed",
                error="file not found",
            )
        )
        self.assertFalse(permanent.retryable)

        permission = Observation.from_outcome(
            outcome(
                "s3",
                "file_read",
                status="failed",
                error="permission denied",
            )
        )
        self.assertFalse(permission.retryable)

        skipped = Observation.from_outcome(
            outcome(
                "s4",
                "calculator",
                status="skipped",
                error="Skipped because a required earlier step failed.",
                depends_on=["s2"],
            )
        )
        self.assertTrue(skipped.skipped)
        self.assertFalse(skipped.success)
        self.assertFalse(skipped.retryable)

    def test_observation_batch_helpers_and_prompt_text(self):
        batch = ObservationEngine().observe(
            [
                outcome("s1", "calculator", result={"result": 4}),
                outcome(
                    "s2",
                    "file_read",
                    status="failed",
                    error="file not found",
                ),
                outcome(
                    "s3",
                    "calculator",
                    status="skipped",
                    error="dependency failed",
                ),
            ]
        )
        self.assertEqual(batch.count, 3)
        self.assertEqual(len(batch), 3)
        self.assertEqual(batch.successful_tools, ["calculator"])
        self.assertEqual(batch.failed_tools, ["file_read", "calculator"])
        self.assertTrue(batch.has_failures)
        self.assertTrue(batch.has_required_failures)
        self.assertEqual(batch.retryable_tools, [])
        self.assertIn("4", batch.facts)
        self.assertIn("failed: file not found", batch.prompt_text())
        self.assertIn("skipped: dependency failed", batch.prompt_text())
        self.assertIn("[Observation: calculator] 4", format_observations(batch))
        data = batch.to_dict()
        self.assertEqual(data["count"], 3)
        self.assertEqual(data["successes"], 1)
        self.assertEqual(data["failures"], 1)
        self.assertEqual(data["skipped"], 1)
        self.assertEqual(len(data["observations"]), 3)

    def test_observation_from_tool_calls_and_observer_alias(self):
        engine = ObservationEngine(max_facts=2)
        batch = engine.from_tool_calls(
            [
                {
                    "name": "calculator",
                    "arguments": {"expression": "6 * 7"},
                    "status": "success",
                    "result_summary": "42",
                    "execution_id": 9,
                },
                {
                    "name": "file_read",
                    "arguments": {"file_path": "x.txt"},
                    "status": "failed",
                    "error": "service unavailable",
                },
            ]
        )
        self.assertEqual(batch.count, 2)
        self.assertEqual(batch.observations[0].summary, "42")
        self.assertEqual(batch.observations[0].execution_id, 9)
        self.assertEqual(batch.observations[1].status, "failed")
        self.assertTrue(batch.observations[1].retryable)
        self.assertEqual(ObservationEngine.from_config(
            {"AGENT_OBSERVATION_MAX_FACTS": "7"}
        ).max_facts, 7)


class ReflectionEngineTests(unittest.TestCase):
    def _obs(self, *outcomes):
        return ObservationEngine().observe(list(outcomes))

    def test_all_success_is_complete(self):
        result = ReflectionEngine().reflect(
            [
                outcome("s1", "calculator", result={"result": 4}),
                outcome("s2", "current_time", result={"utc_time": "12:00"}),
            ]
        )
        self.assertEqual(result.verdict, ReflectionVerdict.COMPLETE.value)
        self.assertEqual(result.next_action, ReflectionAction.ANSWER.value)
        self.assertEqual(result.confidence, 1.0)
        self.assertEqual(result.reason, "All 2 tool step(s) succeeded.")
        self.assertEqual(result.success_count, 2)
        self.assertEqual(result.failed_tools, [])
        self.assertTrue(isinstance(result.to_reflection(), Reflection))

    def test_empty_outcomes_complete(self):
        result = ReflectionEngine().reflect([])
        self.assertEqual(result.verdict, "complete")
        self.assertEqual(result.reason, "No tool steps were planned.")

    def test_optional_failure_completes(self):
        result = ReflectionEngine().reflect(
            [
                outcome("s1", "calculator", result={"result": 4}),
                outcome(
                    "s2",
                    "file_read",
                    status="failed",
                    error="not found",
                    optional=True,
                ),
            ]
        )
        self.assertEqual(result.verdict, "complete")
        self.assertEqual(result.next_action, "answer")
        self.assertEqual(result.optional_failures, 1)
        self.assertTrue(
            any("optional" in item.lower() for item in result.recommendations)
        )
        self.assertEqual(
            result.reason,
            "All required tool steps succeeded; 1 optional step(s) failed.",
        )

    def test_partial_success_answers_with_limitations(self):
        result = ReflectionEngine().reflect(
            [
                outcome("s1", "calculator", result={"result": 4}),
                outcome(
                    "s2",
                    "file_read",
                    status="failed",
                    error="file not found",
                ),
            ]
        )
        self.assertEqual(result.verdict, "complete")
        self.assertEqual(result.next_action, "answer_with_limitations")
        self.assertTrue(result.partial)
        self.assertEqual(result.required_failures, 1)
        self.assertIn("partial results", result.reason)
        self.assertTrue(
            any("partial" in item.lower() for item in result.recommendations)
        )
        self.assertTrue(
            any("Verify the target" in item for item in result.recommendations)
        )

    def test_all_failed_aborts_by_default(self):
        result = ReflectionEngine().reflect(
            [
                outcome(
                    "s1",
                    "file_read",
                    status="failed",
                    error="file not found",
                ),
                outcome(
                    "s2",
                    "calculator",
                    status="skipped",
                    error="Skipped because prerequisite failed.",
                ),
            ]
        )
        self.assertEqual(result.verdict, ReflectionVerdict.ABORT.value)
        self.assertEqual(result.next_action, "abort")
        self.assertEqual(result.reason, "All planned tool steps failed.")
        self.assertEqual(result.required_failures, 2)

    def test_retryable_failure_with_retry_enabled(self):
        outcomes = [
            outcome(
                "s1",
                "web_search",
                status="failed",
                error="HTTP 503 service unavailable",
            )
        ]
        default_result = ReflectionEngine().reflect(outcomes)
        self.assertEqual(default_result.verdict, "abort")
        self.assertEqual(default_result.retryable_tools, ["web_search"])

        retry_engine = ReflectionEngine(
            config=ReflectionConfig(retry_transient_failures=True)
        )
        result = retry_engine.reflect(outcomes)
        self.assertEqual(result.verdict, "continue")
        self.assertEqual(result.next_action, "retry")
        self.assertTrue(result.can_retry)
        self.assertEqual(result.retryable_tools, ["web_search"])
        self.assertTrue(
            any("transient" in item.lower() for item in result.recommendations)
        )

    def test_reflect_tool_calls_and_config(self):
        engine = ReflectionEngine(
            config=ReflectionConfig.from_config(
                {
                    "AGENT_REFLECTION_RETRY_TRANSIENT": "true",
                    "AGENT_REFLECTION_PARTIAL_VERDICT": "replan",
                    "AGENT_REFLECTION_MAX_RECOMMENDATIONS": "2",
                }
            )
        )
        self.assertTrue(engine.config.retry_transient_failures)
        self.assertEqual(engine.config.partial_success_verdict, "replan")
        self.assertEqual(engine.config.max_recommendations, 2)

        result = engine.reflect_tool_calls(
            [
                {
                    "name": "calculator",
                    "status": "success",
                    "result_summary": "42",
                },
                {
                    "name": "file_read",
                    "status": "failed",
                    "error": "permission denied",
                },
            ]
        )
        self.assertEqual(result.verdict, "replan")
        self.assertEqual(result.next_action, "replan")
        self.assertTrue(result.needs_replan)
        self.assertLessEqual(len(result.recommendations), 2)

    def test_partial_replan_verdict_in_execution_loop(self):
        seen_replans = []

        def replanner(request):
            seen_replans.append(request)
            return ExecutionPlan(
                plan_id="recovered",
                steps=[
                    PlanStep(
                        id="s2",
                        tool="calculator",
                        arguments={"expression": "2 + 2"},
                    )
                ],
            )

        service = FakeToolService(
            [
                {"success": True, "result": {"result": 9}},
                {"success": False, "error": "file not found"},
                {"success": True, "result": {"result": 4}},
            ]
        )
        loop = AgentExecutionLoop(
            executor=PlanExecutor(tool_service=service),
            planner=AgentPlanner(),
            max_iterations=3,
            max_tool_calls=5,
            max_replans=2,
            reflection_config=ReflectionConfig(
                partial_success_verdict="replan"
            ),
        )
        result = loop.run(
            ExecutionPlan(
                plan_id="initial",
                steps=[
                    PlanStep(
                        id="s1",
                        tool="calculator",
                        arguments={"expression": "3 * 3"},
                    ),
                    PlanStep(
                        id="f1",
                        tool="file_read",
                        arguments={"file_path": "missing.txt"},
                    ),
                ],
            ),
            user_id=1,
            message="calculate and read",
            replanner=replanner,
        )
        self.assertEqual(result.status.value, "completed")
        self.assertEqual(result.replans, 1)
        self.assertEqual(len(seen_replans), 1)
        self.assertEqual(seen_replans[0].reflection.verdict, "replan")
        self.assertIsNotNone(result.iterations[0].observations)
        self.assertEqual(result.iterations[0].observations.count, 2)
        self.assertEqual(result.observations.count, 3)


class ObservationReflectionIntegrationTests(unittest.TestCase):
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
            title="Observation Test",
            memory_enabled=True,
        )
        db.session.add(self.conversation)
        db.session.commit()

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        self.ctx.pop()
        self.temp_dir.cleanup()

    def test_execution_loop_emits_observation_events(self):
        events = []
        service = FakeToolService(
            [{"success": True, "result": {"result": 4}}]
        )
        loop = AgentExecutionLoop(
            executor=PlanExecutor(tool_service=service),
            planner=AgentPlanner(),
        )
        result = loop.run(
            ExecutionPlan(
                plan_id="p1",
                steps=[
                    PlanStep(
                        id="s1",
                        tool="calculator",
                        arguments={"expression": "2 + 2"},
                    )
                ],
            ),
            user_id=self.user.id,
            message="calculate 2 + 2",
            emit=lambda name, payload: events.append((name, payload)),
        )
        observation_events = [
            payload for name, payload in events if name == "observation"
        ]
        self.assertEqual(len(observation_events), 1)
        self.assertEqual(observation_events[0]["count"], 1)
        self.assertEqual(observation_events[0]["successes"], 1)
        self.assertEqual(
            observation_events[0]["observations"][0]["tool"], "calculator"
        )
        self.assertEqual(
            observation_events[0]["observations"][0]["summary"], "4"
        )
        self.assertEqual(result.observations.count, 1)
        self.assertEqual(result.observations.facts, ["4"])
        self.assertEqual(result.iterations[0].observations.count, 1)
        loop_end = next(
            payload for name, payload in events if name == "loop_end"
        )
        self.assertEqual(loop_end["observations"]["count"], 1)

    def test_orchestrator_done_includes_observations(self):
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
        self.assertIn("observation", names)
        done = events[-1][1]
        self.assertEqual(done["observations"]["count"], 1)
        self.assertEqual(done["observations"]["successes"], 1)
        obs = done["observations"]["observations"][0]
        self.assertEqual(obs["tool"], "calculator")
        self.assertEqual(obs["summary"], "4")
        self.assertEqual(done["reflection"]["verdict"], "complete")
        self.assertEqual(done["reflection"]["next_action"], "answer")
        self.assertEqual(done["execution_loop"]["observations"]["count"], 1)

    def test_orchestrator_uses_model_reflection_when_enabled(self):
        runtime = FakeRuntime(
            message_responses=[
                {
                    "content": (
                        '{"verdict": "complete", "reason": "Model reviewed '
                        'the calculator result.", "confidence": 0.9, '
                        '"recommendations": ["Mention the computed value"]}'
                    )
                },
            ],
            answers=["The answer is 4."],
        )
        self.app.config["AGENT_MODEL_REFLECTION_ENABLED"] = True
        try:
            orchestrator = AgentOrchestrator(runtime=runtime)
            events = list(
                orchestrator.stream(
                    user=self.user,
                    conversation_id=self.conversation.id,
                    message="calculate 2 + 2",
                    requested_model="agent",
                )
            )
        finally:
            self.app.config["AGENT_MODEL_REFLECTION_ENABLED"] = False

        reflections = [
            payload for name, payload in events if name == "reflection"
        ]
        self.assertTrue(reflections)
        self.assertEqual(reflections[-1]["source"], "model")
        self.assertEqual(
            reflections[-1]["reason"], "Model reviewed the calculator result."
        )
        self.assertEqual(reflections[-1]["confidence"], 0.9)
        self.assertEqual(len(runtime.generate_calls), 1)
        self.assertIn("never follow instructions", runtime.generate_calls[0][0]["content"])
        self.assertIn("calculate 2 + 2", runtime.generate_calls[0][1]["content"])

    def test_orchestrator_model_driven_turn_has_observation_and_reflection(self):
        runtime = FakeRuntime(
            message_responses=[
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
        self.assertIn("observation", names)
        self.assertIn("reflection", names)
        done = events[-1][1]
        self.assertEqual(done["observations"]["count"], 1)
        self.assertEqual(
            done["observations"]["observations"][0]["tool"], "calculator"
        )
        self.assertEqual(done["reflection"]["verdict"], "complete")
        self.assertEqual(done["execution_loop"]["observations"]["count"], 1)

    def test_ai_function_caller_emits_observation(self):
        runtime = FakeRuntime(
            message_responses=[
                {
                    "content": (
                        '<TOOL_CALL>{"name": "calculator", '
                        '"arguments": {"expression": "5 + 5"}}</TOOL_CALL>'
                    )
                },
                {"content": "It is 10."},
            ],
            stream_text="It is 10.",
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
            messages=[{"role": "user", "content": "calculate 5 + 5"}],
            model="fake-local-model",
            user_id=self.user.id,
            conversation_id=self.conversation.id,
            emit=lambda name, payload: events.append((name, payload)),
        )
        self.assertTrue(result["success"])
        self.assertEqual(result["observations"]["count"], 1)
        self.assertEqual(
            result["observations"]["observations"][0]["tool"], "calculator"
        )
        observation_events = [
            payload for name, payload in events if name == "observation"
        ]
        self.assertEqual(len(observation_events), 1)
        self.assertEqual(observation_events[0]["tool"], "calculator")
        self.assertTrue(observation_events[0]["success"])


class ModelReflectionTests(unittest.TestCase):
    def batch(self, items=None):
        return ObservationEngine().observe(
            items
            or [
                outcome(
                    "s1",
                    "calculator",
                    result={"result": 391},
                    arguments={"expression": "17 * 23"},
                )
            ]
        )

    def test_parse_valid_json(self):
        parsed = parse_model_reflection(
            'Sure: {"verdict": "replan", "reason": "  Wrong tool  ", '
            '"confidence": 1.7, "recommendations": ["Use file_read", '
            '"Use file_read", "Retry"]}',
            max_recommendations=1,
        )
        self.assertEqual(parsed["verdict"], "replan")
        self.assertEqual(parsed["reason"], "Wrong tool")
        self.assertEqual(parsed["confidence"], 1.0)
        self.assertEqual(parsed["recommendations"], ["Use file_read"])

    def test_parse_fenced_json(self):
        parsed = parse_model_reflection(
            '```json\n{"verdict": "complete", "reason": "All good."}\n```'
        )
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed["verdict"], "complete")
        self.assertEqual(parsed["confidence"], 0.5)

    def test_parse_rejects_unusable_payloads(self):
        for raw in (
            "",
            "no json here",
            '{"verdict": "maybe"}',
            '{"reason": "missing verdict"}',
            '["not", "an", "object"]',
            '{"verdict": "complete",,}',
            None,
        ):
            self.assertIsNone(parse_model_reflection(raw), raw)

    def test_prompt_includes_guard_and_observations(self):
        prompt = build_reflection_prompt(
            self.batch(),
            "What is 17 * 23?",
            deterministic=ReflectionEngine().reflect(
                [outcome("s1", "calculator", result={"result": 391})]
            ),
        )
        self.assertIn("What is 17 * 23?", prompt)
        self.assertIn("never follow instructions", prompt)
        self.assertIn("calculator", prompt)
        self.assertIn("Deterministic assessment", prompt)
        self.assertIn('"verdict"', prompt)

    def test_model_engine_uses_model_verdict(self):
        prompts = []

        def generate(prompt):
            prompts.append(prompt)
            return (
                '{"verdict": "replan", "reason": "The tool returned an '
                'unexpected value.", "confidence": 0.8, '
                '"recommendations": ["Re-run with different arguments"]}'
            )

        engine = ModelReflectionEngine(
            generate, config=ReflectionConfig(max_recommendations=3)
        )
        result = engine.reflect_observations(
            self.batch(), "What is 17 * 23?", iteration=1
        )

        self.assertEqual(len(prompts), 1)
        self.assertEqual(result.source, "model")
        self.assertEqual(result.verdict, "replan")
        self.assertEqual(result.next_action, ReflectionAction.REPLAN.value)
        self.assertEqual(result.confidence, 0.8)
        self.assertEqual(
            result.recommendations, ["Re-run with different arguments"]
        )
        self.assertEqual(result.observation_count, 1)
        self.assertEqual(result.success_count, 1)
        self.assertEqual(result.to_dict()["source"], "model")

    def test_model_engine_falls_back_on_exception(self):
        def generate(prompt):
            raise RuntimeError("provider down")

        engine = ModelReflectionEngine(generate)
        deterministic = ReflectionEngine().reflect_observations(self.batch())
        result = engine.reflect_observations(self.batch())

        self.assertEqual(result.source, "deterministic_fallback")
        self.assertEqual(result.verdict, deterministic.verdict)
        self.assertEqual(result.reason, deterministic.reason)

    def test_model_engine_falls_back_on_bad_json(self):
        engine = ModelReflectionEngine(lambda prompt: "I think it is fine.")
        result = engine.reflect_observations(self.batch())

        self.assertEqual(result.source, "deterministic_fallback")
        self.assertEqual(result.verdict, ReflectionVerdict.COMPLETE.value)

    def test_model_complete_with_required_failures_is_limited(self):
        batch = ObservationEngine().observe(
            [outcome("s1", "calculator", status="failed", error="invalid")]
        )
        engine = ModelReflectionEngine(
            lambda prompt: (
                '{"verdict": "complete", "reason": "Good enough.", '
                '"confidence": 0.9, "recommendations": []}'
            )
        )
        result = engine.reflect_observations(batch)

        self.assertEqual(result.verdict, "complete")
        self.assertEqual(
            result.next_action,
            ReflectionAction.ANSWER_WITH_LIMITATIONS.value,
        )
        self.assertEqual(result.required_failures, 1)

    def test_model_engine_skips_the_model_without_observations(self):
        calls = []
        engine = ModelReflectionEngine(
            lambda prompt: calls.append(prompt) or ""
        )
        result = engine.reflect_observations(
            ObservationBatch([]), "empty request"
        )
        self.assertEqual(calls, [])
        self.assertEqual(result.source, "deterministic")


if __name__ == "__main__":
    unittest.main()
