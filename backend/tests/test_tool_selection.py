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

from app import create_app  # noqa: E402
from app.agents.orchestrator import AgentOrchestrator  # noqa: E402
from app.agents.planner import AgentPlanner  # noqa: E402
from app.agents.provider_runtime import RouteDecision  # noqa: E402
from app.agents.tool_selector import (  # noqa: E402
    ToolSelectionContext,
    ToolSelector,
    merge_tool_selections,
)
from app.extensions import db  # noqa: E402
from app.models import (  # noqa: E402
    Conversation,
    DocumentSession,
    ToolExecution,
    UploadedFile,
    User,
)
from app.services.ai_function_calling import (  # noqa: E402
    AIFunctionCaller,
    build_tool_system_prompt,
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


class ToolSelectionTestCase(unittest.TestCase):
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
        self.client = self.app.test_client()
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
            title="Tool Selection Test",
            memory_enabled=True,
        )
        db.session.add(self.conversation)
        db.session.commit()
        self.selector = ToolSelector()

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        self.ctx.pop()
        self.temp_dir.cleanup()

    def _document_metadata(self, original="notes.txt", stored="notes.txt"):
        return {
            "id": 1,
            "user_id": self.user.id,
            "original_filename": original,
            "stored_filename": stored,
        }

    # -- selector ranking/selection --------------------------------------
    def test_selector_ranks_and_selects_relevant_tools(self):
        time_selection = self.selector.select(
            ToolSelectionContext(message="What time is it?", user_id=self.user.id)
        )
        self.assertEqual(time_selection.source, "relevance")
        self.assertEqual(time_selection.autonomous_tool_names, ["current_time"])
        self.assertNotIn("calculator", time_selection.autonomous_tool_names)
        self.assertIn("current_time", time_selection.rationale)
        self.assertGreater(time_selection.scores["current_time"], 0)

        math_selection = self.selector.select(
            ToolSelectionContext(message="calculate 12 * 12", user_id=self.user.id)
        )
        self.assertEqual(math_selection.autonomous_tool_names, ["calculator"])
        self.assertEqual(
            math_selection.selected[0].matched_arguments,
            {"expression": "12 * 12"},
        )
        self.assertGreater(math_selection.scores["calculator"], 0.5)

        word_math = self.selector.select(
            ToolSelectionContext(
                message="What is six times seven?", user_id=self.user.id
            )
        )
        self.assertEqual(word_math.autonomous_tool_names, ["calculator"])

        multi = self.selector.select(
            ToolSelectionContext(
                message="clock time and calculate", user_id=self.user.id
            )
        )
        self.assertEqual(
            multi.autonomous_tool_names, ["current_time", "calculator"]
        )

        document = self._document_metadata()
        file_selection = self.selector.select(
            ToolSelectionContext(
                message="Read notes.txt",
                documents=[document],
                user_id=self.user.id,
            )
        )
        self.assertEqual(file_selection.autonomous_tool_names, ["file_read"])
        self.assertEqual(
            file_selection.selected[0].matched_arguments,
            {"file_path": f"{self.user.id}/notes.txt"},
        )

        summary = self.selector.select(
            ToolSelectionContext(
                message="Summarize the attached file",
                documents=[document],
                user_id=self.user.id,
            )
        )
        self.assertEqual(summary.autonomous_tool_names, ["file_read"])

        payload = file_selection.to_dict()
        self.assertIn("selected_tools", payload)
        self.assertIn("scores", payload)
        self.assertTrue(payload["selection_id"].startswith("sel_"))

    def test_selector_surfaces_confirmation_gated_tools_separately(self):
        selection = self.selector.select(
            ToolSelectionContext(
                message="Run the calculation tool", user_id=self.user.id
            )
        )
        self.assertEqual(selection.source, "gated_only")
        self.assertEqual(selection.autonomous_tool_names, [])
        self.assertEqual(
            sorted(selection.gated_tool_names), ["calculation", "code_execution"]
        )
        gated = selection.gated[0]
        self.assertTrue(gated.requires_confirmation)
        self.assertEqual(gated.permission, "write")
        payload = selection.to_dict()
        self.assertEqual(
            sorted(payload["gated_tools"]), ["calculation", "code_execution"]
        )
        self.assertEqual(payload["selected_tools"], [])

    def test_selector_fallback_and_empty_policy_cases(self):
        fallback = self.selector.select(
            ToolSelectionContext(message="hello", user_id=self.user.id)
        )
        self.assertEqual(fallback.source, "fallback")
        self.assertEqual(
            fallback.autonomous_tool_names,
            ["calculator", "current_time", "file_read"],
        )
        self.assertNotIn("calculation", fallback.autonomous_tool_names)

        disabled = ToolSelector(allow_fallback_tools=False).select(
            ToolSelectionContext(message="hello", user_id=self.user.id)
        )
        self.assertEqual(disabled.source, "empty")
        self.assertEqual(disabled.autonomous_tool_names, [])

        no_tools = self.selector.select(
            ToolSelectionContext(
                message="answer directly without tools", user_id=self.user.id
            )
        )
        self.assertEqual(no_tools.source, "empty")
        self.assertFalse(no_tools.has_tools)

        autonomy_off = self.selector.select(
            ToolSelectionContext(
                message="calculate 2 + 2",
                tool_autonomy_enabled=False,
                user_id=self.user.id,
            )
        )
        self.assertEqual(autonomy_off.source, "empty")

        capped = ToolSelector(max_tools=1).select(
            ToolSelectionContext(
                message="clock time and calculate", user_id=self.user.id
            )
        )
        self.assertEqual(capped.autonomous_tool_names, ["current_time"])
        self.assertTrue(
            any(
                candidate.name == "calculator"
                and candidate.excluded_reason
                for candidate in capped.excluded
            )
        )

        allowlisted = self.selector.select(
            ToolSelectionContext(
                message="what time is it?",
                allowed_tools=["calculator"],
                user_id=self.user.id,
            )
        )
        self.assertNotIn("current_time", allowlisted.autonomous_tool_names)
        self.assertEqual(allowlisted.source, "fallback")
        excluded = {c.name: c for c in allowlisted.excluded}
        self.assertIn("allowlist", excluded["current_time"].excluded_reason)

        restricted = self.selector.select(
            ToolSelectionContext(
                message="calculate 2 + 2",
                allowed_permissions=("admin",),
                user_id=self.user.id,
            )
        )
        self.assertEqual(restricted.source, "empty")
        self.assertTrue(
            all(c.excluded_reason for c in restricted.excluded)
        )

        excluded_tool = self.selector.select(
            ToolSelectionContext(
                message="calculate 2 + 2",
                exclude_tools=["calculator"],
                user_id=self.user.id,
            )
        )
        self.assertNotIn("calculator", excluded_tool.autonomous_tool_names)
        by_name = {c.name: c for c in excluded_tool.excluded}
        self.assertIn("excluded", by_name["calculator"].excluded_reason)

    def test_merge_tool_selections_keeps_existing_and_adds_new(self):
        base_context = ToolSelectionContext(
            message="Summarize the attached file",
            documents=[self._document_metadata()],
            user_id=self.user.id,
        )
        initial = self.selector.select(base_context)
        self.assertEqual(initial.autonomous_tool_names, ["file_read"])

        refreshed = self.selector.select(
            ToolSelectionContext(
                message="Summarize the attached file\n\n"
                "Tool observations:\nWhat time is it?",
                documents=[self._document_metadata()],
                used_tools=["file_read"],
                user_id=self.user.id,
            )
        )
        merged = merge_tool_selections(initial, refreshed)
        self.assertIn("file_read", merged.autonomous_tool_names)
        self.assertIn("current_time", merged.autonomous_tool_names)
        # Adding tools changes the selection signature.
        self.assertNotEqual(merged.signature, initial.signature)

        # A broad fallback refresh never dilutes a focused selection.
        broad = self.selector.select(
            ToolSelectionContext(message="hello", user_id=self.user.id)
        )
        kept = merge_tool_selections(initial, broad)
        self.assertEqual(kept.autonomous_tool_names, ["file_read"])

    # -- dynamic prompt/schema exposure ----------------------------------
    def test_dynamic_prompt_exposes_only_selected_schemas(self):
        selection = self.selector.select(
            ToolSelectionContext(message="What time is it?", user_id=self.user.id)
        )
        prompt = build_tool_system_prompt(
            selection.autonomous_definitions,
            gated_tools=selection.gated_definitions,
            selection_note=selection.prompt_note,
        )
        self.assertIn('"name": "current_time"', prompt)
        self.assertNotIn('"name": "calculator"', prompt)
        self.assertNotIn('"name": "file_read"', prompt)
        self.assertNotIn('"name": "calculation"', prompt)
        self.assertIn("Only the tools exposed for this request", prompt)

        gated = self.selector.select(
            ToolSelectionContext(
                message="Run the calculation tool", user_id=self.user.id
            )
        )
        gated_prompt = build_tool_system_prompt(
            gated.autonomous_definitions,
            gated_tools=gated.gated_definitions,
            selection_note=gated.prompt_note,
        )
        self.assertIn('"name": "calculation"', gated_prompt)
        self.assertIn("Confirmation-gated tools", gated_prompt)
        self.assertNotIn('"name": "calculator"', gated_prompt)

        # Legacy no-argument prompt still lists the full registry.
        legacy_prompt = build_tool_system_prompt()
        for name in ("calculator", "current_time", "file_read", "calculation"):
            self.assertIn(f'"name": "{name}"', legacy_prompt)

    def test_orchestrator_exposes_only_selected_tools_and_emits_event(self):
        runtime = FakeRuntime(
            message_responses=[
                {
                    "content": "The answer is ready.",
                    "provider": "ollama",
                    "model": "fake-local-model",
                }
            ],
            stream_text="The answer is ready.",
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
        self.assertIn("tool_selection", names)

        selection_event = next(
            payload for name, payload in events if name == "tool_selection"
        )
        self.assertEqual(selection_event["selected_tools"], ["calculator"])
        self.assertEqual(selection_event["gated_tools"], [])
        self.assertEqual(selection_event["source"], "relevance")

        decision_event = next(
            payload for name, payload in events if name == "decision"
        )
        self.assertEqual(decision_event["strategy"], "model_tools")
        self.assertEqual(
            decision_event["metadata"]["selected_tools"], ["calculator"]
        )
        self.assertIn(
            "selected_tool:calculator", decision_event["signals"]
        )

        # The model only saw the selected tool schema.
        system_prompt = runtime.generate_calls[0][0]["content"]
        self.assertIn('"name": "calculator"', system_prompt)
        self.assertNotIn('"name": "current_time"', system_prompt)
        self.assertNotIn('"name": "file_read"', system_prompt)
        self.assertNotIn('"name": "calculation"', system_prompt)

        done = events[-1][1]
        self.assertEqual(done["tool_selection"]["selected_tools"], ["calculator"])

    def test_agent_run_payload_includes_tool_selection(self):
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
                    "content": "The answer is 42.",
                    "provider": "ollama",
                    "model": "fake-local-model",
                },
            ],
            stream_text="The answer is 42.",
        )
        orchestrator = AgentOrchestrator(runtime=runtime)
        payload = orchestrator.run(
            user=self.user,
            conversation_id=self.conversation.id,
            message="What is six times seven?",
            requested_model="agent",
        )
        self.assertEqual(payload["tool_selection"]["selected_tools"], ["calculator"])
        self.assertEqual(
            payload["decision"]["metadata"]["selected_tools"], ["calculator"]
        )
        self.assertEqual(payload["tool_calls"][0]["name"], "calculator")
        self.assertEqual(payload["tool_calls"][0]["status"], "success")

    # -- invalid, unselected, and gated calls ----------------------------
    def test_invalid_and_unselected_tool_calls_are_rejected(self):
        runtime = FakeRuntime(
            message_responses=[
                {
                    "content": (
                        '<TOOL_CALL>{"name": "definitely_not_a_tool", '
                        '"arguments": {}}</TOOL_CALL>'
                    )
                },
                {
                    "content": (
                        '<TOOL_CALL>{"name": "current_time", '
                        '"arguments": {}}</TOOL_CALL>'
                    )
                },
                {
                    "content": (
                        '<TOOL_CALL>{"name": "calculator", '
                        '"arguments": {"expression": 123}}</TOOL_CALL>'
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
        tool_errors = [
            payload for name, payload in events if name == "tool_error"
        ]
        self.assertGreaterEqual(len(tool_errors), 3)
        messages = " ".join(error["message"] for error in tool_errors)
        self.assertIn("Unknown tool", messages)
        self.assertIn("not available for this request", messages)
        self.assertIn("must be a string", messages)

        # Rejected calls never hit the execution service.
        self.assertIsNone(
            ToolExecution.query.filter_by(tool_name="current_time").first()
        )
        self.assertEqual(
            ToolExecution.query.filter_by(tool_name="definitely_not_a_tool").count(),
            0,
        )
        self.assertEqual(
            ToolExecution.query.filter_by(tool_name="calculator").count(),
            1,
        )
        done = events[-1][1]
        self.assertEqual(
            [call["name"] for call in done["tool_calls"]], ["calculator"]
        )
        self.assertEqual(done["assistant_message"]["content"], "The answer is 42.")

        # Every exposed prompt stayed limited to the selected tool.
        for call_messages in runtime.generate_calls:
            system_prompt = call_messages[0]["content"]
            self.assertIn('"name": "calculator"', system_prompt)
            self.assertNotIn('"name": "current_time"', system_prompt)

    def test_confirmation_gated_tool_requires_approval(self):
        runtime = FakeRuntime(
            message_responses=[
                {
                    "content": (
                        '<TOOL_CALL>{"name": "calculation", '
                        '"arguments": {"code": "2 + 2"}}</TOOL_CALL>'
                    )
                },
                {"content": "I need approval before running that tool."},
            ],
            stream_text="I need approval before running that tool.",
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
        selection_event = next(
            payload for name, payload in events if name == "tool_selection"
        )
        self.assertEqual(selection_event["selected_tools"], [])
        self.assertEqual(
            sorted(selection_event["gated_tools"]), ["calculation", "code_execution"]
        )
        self.assertEqual(selection_event["source"], "gated_only")

        self.assertIn("confirmation_required", names)
        self.assertIn("tool_error", names)
        self.assertNotIn("tool_start", names)
        self.assertIsNone(
            ToolExecution.query.filter_by(tool_name="calculation").first()
        )
        done = events[-1][1]
        self.assertEqual(done["tool_calls"], [])
        self.assertEqual(
            done["assistant_message"]["content"],
            "I need approval before running that tool.",
        )

        gated_prompt = runtime.generate_calls[0][0]["content"]
        self.assertIn('"name": "calculation"', gated_prompt)
        self.assertIn("Confirmation-gated tools", gated_prompt)
        self.assertNotIn('"name": "calculator"', gated_prompt)

    # -- multi-step dynamic calling --------------------------------------
    def test_multi_step_dynamic_tool_calls_through_orchestrator(self):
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
                        '"arguments": {"expression": "6 * 7"}}</TOOL_CALL>'
                    )
                },
                {"content": "It is now, and 6 * 7 is 42."},
            ],
            stream_text="It is now, and 6 * 7 is 42.",
        )
        orchestrator = AgentOrchestrator(runtime=runtime)
        events = list(
            orchestrator.stream(
                user=self.user,
                conversation_id=self.conversation.id,
                message="clock time and calculate",
                requested_model="agent",
            )
        )
        selection_event = next(
            payload for name, payload in events if name == "tool_selection"
        )
        self.assertEqual(
            selection_event["selected_tools"], ["current_time", "calculator"]
        )
        self.assertEqual(
            ToolExecution.query.count(),
            2,
        )
        done = events[-1][1]
        self.assertEqual(
            [call["name"] for call in done["tool_calls"]],
            ["current_time", "calculator"],
        )
        self.assertEqual(
            [call["status"] for call in done["tool_calls"]],
            ["success", "success"],
        )
        self.assertEqual(done["assistant_message"]["content"], "It is now, and 6 * 7 is 42.")

        # Both selected tools stay exposed across steps; file_read never is.
        for call_messages in runtime.generate_calls:
            system_prompt = call_messages[0]["content"]
            self.assertIn('"name": "current_time"', system_prompt)
            self.assertIn('"name": "calculator"', system_prompt)
            self.assertNotIn('"name": "file_read"', system_prompt)

    def test_dynamic_refresh_exposes_tool_found_in_observation(self):
        document = self._document_metadata()
        user_dir = os.path.join(self.temp_dir.name, str(self.user.id))
        os.makedirs(user_dir, exist_ok=True)
        with open(
            os.path.join(user_dir, "notes.txt"), "w", encoding="utf-8"
        ) as handle:
            handle.write("What time is it? Also tell me today's date.")

        selection_context = ToolSelectionContext(
            message="Summarize the attached file",
            documents=[document],
            allowed_tools=AgentPlanner.available_tool_names(),
            allowed_permissions=("read",),
            user_id=self.user.id,
        )
        initial = self.selector.select(selection_context)
        self.assertEqual(initial.autonomous_tool_names, ["file_read"])

        runtime = FakeRuntime(
            message_responses=[
                {
                    "content": (
                        '<TOOL_CALL>{"name": "file_read", '
                        f'"arguments": {{"file_path": "{self.user.id}/notes.txt"}}}}'
                        "</TOOL_CALL>"
                    )
                },
                {
                    "content": (
                        '<TOOL_CALL>{"name": "current_time", '
                        '"arguments": {}}</TOOL_CALL>'
                    )
                },
                {"content": "The file asks for the time and today's date."},
            ],
            stream_text="The file asks for the time and today's date.",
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
                {"role": "user", "content": "Summarize the attached file"},
            ],
            model="fake-local-model",
            user_id=self.user.id,
            conversation_id=self.conversation.id,
            emit=lambda name, payload: events.append((name, payload)),
            selection=initial,
            selection_context=selection_context,
            tool_selector=self.selector,
        )

        self.assertTrue(result["success"])
        self.assertEqual(
            result["answer"], "The file asks for the time and today's date."
        )
        self.assertEqual(
            [call["name"] for call in result["tool_calls"]],
            ["file_read", "current_time"],
        )
        self.assertEqual(ToolExecution.query.count(), 2)

        # Initial prompt exposes only file_read; after observing the file
        # content, the refreshed selection additionally exposes current_time.
        first_prompt = runtime.generate_calls[0][0]["content"]
        self.assertIn('"name": "file_read"', first_prompt)
        self.assertNotIn('"name": "current_time"', first_prompt)

        second_prompt = runtime.generate_calls[1][0]["content"]
        self.assertIn('"name": "file_read"', second_prompt)
        self.assertIn('"name": "current_time"', second_prompt)
        self.assertNotIn('"name": "calculator"', second_prompt)

        selection_events = [
            payload for name, payload in events if name == "tool_selection"
        ]
        self.assertEqual(len(selection_events), 1, selection_events)
        refresh = selection_events[0]
        self.assertTrue(refresh["refresh"])
        self.assertEqual(refresh["step"], 2)
        self.assertIn("current_time", refresh["selected_tools"])
        self.assertIn("file_read", refresh["selected_tools"])

    def test_empty_selection_falls_back_to_direct_answer(self):
        runtime = FakeRuntime(answers=["I can answer that directly."])
        orchestrator = AgentOrchestrator(
            runtime=runtime,
            tool_selector=ToolSelector(allow_fallback_tools=False),
        )
        events = list(
            orchestrator.stream(
                user=self.user,
                conversation_id=self.conversation.id,
                message="Use a tool to help",
                requested_model="agent",
            )
        )
        names = [name for name, _ in events]
        self.assertIn("tool_selection", names)
        selection_event = next(
            payload for name, payload in events if name == "tool_selection"
        )
        self.assertEqual(selection_event["selected_tools"], [])
        self.assertEqual(selection_event["gated_tools"], [])
        self.assertNotIn("tool_start", names)
        self.assertEqual(runtime.generate_calls, [])
        self.assertEqual(len(runtime.answer_calls), 1)
        done = events[-1][1]
        self.assertEqual(
            done["assistant_message"]["content"], "I can answer that directly."
        )
        self.assertEqual(done["tool_calls"], [])
        self.assertIn("No relevant tool", done["reflection"]["reason"])

    # -- configuration and API surface -----------------------------------
    def test_tool_selection_config_limits_exposed_schemas(self):
        runtime = FakeRuntime(
            message_responses=[{"content": "Done."}],
            stream_text="Done.",
        )
        self.app.config["AGENT_MAX_SELECTED_TOOLS"] = 1
        orchestrator = AgentOrchestrator(runtime=runtime)
        events = list(
            orchestrator.stream(
                user=self.user,
                conversation_id=self.conversation.id,
                message="clock time and calculate",
                requested_model="agent",
            )
        )
        selection_event = next(
            payload for name, payload in events if name == "tool_selection"
        )
        self.assertEqual(selection_event["selected_tools"], ["current_time"])
        system_prompt = runtime.generate_calls[0][0]["content"]
        self.assertIn('"name": "current_time"', system_prompt)
        self.assertNotIn('"name": "calculator"', system_prompt)

        # A non-streaming agent chat call returns the selection metadata.
        self.app.config["AGENT_MAX_SELECTED_TOOLS"] = 4
        runtime2 = FakeRuntime(
            message_responses=[{"content": "Done."}],
            stream_text="Done.",
        )
        with patch(
            "app.agents.orchestrator.ProviderRuntime",
            return_value=runtime2,
        ):
            from flask_jwt_extended import create_access_token

            token = create_access_token(identity=str(self.user.id))
            response = self.client.post(
                "/api/chat/agent",
                headers={"Authorization": f"Bearer {token}"},
                json={
                    "conversation_id": self.conversation.id,
                    "message": "What is six times seven?",
                    "stream": False,
                },
            )
        self.assertEqual(response.status_code, 200)
        body = response.get_json()
        self.assertEqual(
            body["tool_selection"]["selected_tools"], ["calculator"]
        )


if __name__ == "__main__":
    unittest.main()
