"""Opt-in live integration tests against the real Gemini API.

Run with::

    RUN_LIVE_GEMINI_TESTS=1 python -m pytest tests/test_live_gemini.py -q

The default backend suite skips this module so it remains offline and fast.
Ollama is deliberately patched to fail in every Gemini test: explicit Gemini
requests must never fall through to the local provider. Credentials are read
only from the environment / ``.env`` through Flask config and are never
printed or asserted in messages.
"""

import json
import os
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from flask_jwt_extended import create_access_token

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from config import Config  # noqa: E402

Config.SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
Config.JWT_SECRET_KEY = "test-jwt-secret-key-for-unit-tests"
Config.SECRET_KEY = "test-secret-key"

from app import create_app  # noqa: E402
from app.agents.ai_router import UnifiedAIRouter  # noqa: E402
from app.agents.multi_agent.agent_supervisor import AgentSupervisor  # noqa: E402
from app.agents.orchestrator import AgentOrchestrator  # noqa: E402
from app.agents.provider_runtime import ProviderRuntime  # noqa: E402
from app.extensions import db  # noqa: E402
from app.models import Conversation, Message, User  # noqa: E402
from app.orchestration.unified_workflow_service import (  # noqa: E402
    UnifiedWorkflowService,
)
from app.services import ollama_service  # noqa: E402
from app.services.chat_response_service import ChatResponseService  # noqa: E402
from app.services.gemini_service import (  # noqa: E402
    GeminiProviderError,
    GeminiService,
    create_client,
    model_chain,
)

RUN_LIVE_GEMINI_TESTS = os.getenv(
    "RUN_LIVE_GEMINI_TESTS", ""
).strip().lower() in ("1", "true", "yes", "on")

LIVE_SKIP_REASON = (
    "Live Gemini tests are opt-in; set RUN_LIVE_GEMINI_TESTS=1 to run."
)


def _parse_sse(body):
    events = []
    for block in body.split("\n\n"):
        lines = block.splitlines()
        if not lines:
            continue
        event_name = next(
            (line[len("event: "):] for line in lines
             if line.startswith("event: ")),
            None,
        )
        data_line = next(
            (line[len("data: "):] for line in lines
             if line.startswith("data: ")),
            None,
        )
        if event_name is None:
            continue
        payload = json.loads(data_line) if data_line else None
        events.append((event_name, payload))
    return events


@unittest.skipUnless(RUN_LIVE_GEMINI_TESTS, LIVE_SKIP_REASON)
class LiveGeminiTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ollama_guard = [
            patch(
                "app.services.ollama_service.OllamaService.generate_response",
                side_effect=AssertionError(
                    "Ollama was called for an explicit Gemini request"
                ),
            ),
            patch(
                "app.services.ollama_service.stream_response",
                side_effect=AssertionError(
                    "Ollama was called for an explicit Gemini request"
                ),
            ),
            patch.object(
                ollama_service.client,
                "chat",
                side_effect=AssertionError(
                    "Ollama was called for an explicit Gemini request"
                ),
            ),
            patch(
                "app.services.chat_response_service.ChatResponseService.ask_ollama",
                side_effect=AssertionError(
                    "Ollama was called for an explicit Gemini request"
                ),
            ),
            patch(
                "app.services.chat_response_service.ChatResponseService.stream_ollama",
                side_effect=AssertionError(
                    "Ollama was called for an explicit Gemini request"
                ),
            ),
        ]
        for guard in cls.ollama_guard:
            guard.start()

    @classmethod
    def tearDownClass(cls):
        for guard in reversed(cls.ollama_guard):
            guard.stop()

    def setUp(self):
        self.app = create_app()
        self.app.config.update(
            TESTING=True,
            SQLALCHEMY_DATABASE_URI="sqlite:///:memory:",
            JWT_SECRET_KEY="test-jwt-secret-key-for-unit-tests",
            SECRET_KEY="test-secret-key",
            GEMINI_ENABLED=True,
            GEMINI_CACHE_TTL_MS=0,
            OLLAMA_ENABLED=True,
            AGENT_ADAPTIVE_PLANNING=False,
            AGENT_CORRECTION_ROUNDS=0,
            AGENT_EVIDENCE_REQUESTS=0,
            AGENT_MAX_AGENT_RETRIES=0,
            # Keep the live workflow focused on Gemini generation. Running
            # model-generated tests would pause for human approval.
            CODING_AGENT_RUN_TESTS=False,
        )
        self.ctx = self.app.app_context()
        self.ctx.push()
        db.drop_all()
        db.create_all()

        self.configured_model = self.app.config.get("GEMINI_MODEL")
        self.user = User(
            name="live-gemini-tester",
            email="live-gemini-tester@example.com",
            password_hash="hashed",
            is_active=True,
        )
        db.session.add(self.user)
        db.session.commit()
        self.conversation = Conversation(
            user_id=self.user.id,
            title="Live Gemini test",
        )
        db.session.add(self.conversation)
        db.session.commit()
        self.headers = {
            "Authorization": "Bearer "
            + create_access_token(identity=str(self.user.id))
        }
        self.client = self.app.test_client()

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        self.ctx.pop()

    # -- Connectivity and configured credentials -------------------------
    def test_configured_api_key_and_model_availability(self):
        api_key = self.app.config.get("GEMINI_API_KEY")
        self.assertTrue(
            isinstance(api_key, str) and api_key.strip(),
            "GEMINI_API_KEY must be configured via environment/.env",
        )
        model_name = self.app.config.get("GEMINI_MODEL")
        self.assertTrue(
            isinstance(model_name, str) and model_name.strip(),
            "GEMINI_MODEL must be configured",
        )
        timeout_ms = int(self.app.config.get("GEMINI_TIMEOUT_MS") or 15000)

        client = create_client(api_key, timeout_ms)
        try:
            model_info = client.models.get(model=model_name)
        finally:
            close = getattr(client, "close", None)
            if callable(close):
                close()

        self.assertIsNotNone(model_info)
        info_name = str(getattr(model_info, "name", "") or "")
        if info_name:
            self.assertTrue(
                info_name == model_name
                or info_name.endswith("/" + model_name),
                "Configured Gemini model is not available",
            )

    # -- Service and router paths ----------------------------------------
    def test_gemini_service_generate_and_stream(self):
        result = GeminiService.generate_response(
            "Reply with the single word: pong."
        )
        self.assertTrue(result["success"])
        self.assertEqual(result["provider"], "gemini")
        self.assertIn(result["model"], model_chain())
        self.assertTrue(result["answer"].strip())

        chunks = list(
            GeminiService.stream_response("Count from one to three.")
        )
        self.assertTrue(chunks)
        self.assertTrue(
            all(model in model_chain() for model, _text in chunks),
            chunks,
        )
        text = "".join(text for _model, text in chunks)
        self.assertTrue(text.strip())

    def test_unified_router_cloud_and_explicit_gemini(self):
        for requested in ("cloud", "gemini"):
            result = UnifiedAIRouter.generate(
                "Reply with one short word.", requested
            )
            self.assertEqual(result["provider"], "gemini")
            self.assertIn(result["model"], model_chain())
            self.assertTrue(result["answer"].strip())
            self.assertEqual(
                result["classification"]["provider"], "gemini"
            )

    def test_provider_runtime_gemini_messages_and_stream(self):
        runtime = ProviderRuntime()
        route = runtime.resolve_route("hello", "gemini")
        self.assertEqual(route.mode, "cloud")
        self.assertEqual(route.provider, "gemini")
        self.assertEqual(route.model_name, self.configured_model)

        messages = [
            {"role": "user", "content": "Reply with one short word."}
        ]
        generated = runtime.generate_messages(
            messages, provider="gemini", model=route.model_name
        )
        self.assertEqual(generated["provider"], "gemini")
        self.assertIn(generated["model"], model_chain())
        self.assertTrue(generated["content"].strip())

        streamed = "".join(
            runtime.stream_messages(
                messages, provider="gemini", model=route.model_name
            )
        )
        self.assertTrue(streamed.strip())

    def test_chat_response_service_gemini_generate_and_stream(self):
        service = ChatResponseService()
        self.assertEqual(
            service.gemini_api_key,
            self.app.config.get("GEMINI_API_KEY"),
        )
        self.assertEqual(service.gemini_model, self.configured_model)
        self.assertEqual(
            service.gemini_timeout_ms,
            int(self.app.config.get("GEMINI_TIMEOUT_MS") or 120000),
        )

        answer, provider = service.generate(
            "Reply with one short word.", provider="cloud"
        )
        self.assertEqual(provider, "gemini")
        self.assertTrue(answer.strip())

        selected_provider, generator = service.stream_generate(
            "Count from one to three.", provider="cloud"
        )
        self.assertEqual(selected_provider, "gemini")
        self.assertTrue("".join(generator).strip())

    # -- HTTP API paths ---------------------------------------------------
    def test_unified_chat_api_gemini_non_stream_and_stream(self):
        response = self.client.post(
            "/api/chat",
            headers=self.headers,
            json={
                "conversation_id": self.conversation.id,
                "message": "Reply with one short word.",
                "mode": "cloud",
                "stream": False,
            },
        )
        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertTrue(payload["success"])
        self.assertEqual(payload["provider"], "gemini")
        self.assertIn(payload["model_name"], model_chain())
        self.assertTrue(
            payload["assistant_message"]["content"].strip()
        )

        response = self.client.post(
            "/api/chat",
            headers=self.headers,
            json={
                "conversation_id": self.conversation.id,
                "message": "Reply with one short word.",
                "mode": "gemini",
                "stream": True,
            },
        )
        self.assertEqual(response.status_code, 200)
        events = _parse_sse(response.get_data(as_text=True))
        names = [name for name, _ in events]
        self.assertIn("token", names)
        self.assertIn("done", names)
        self.assertNotIn("error", names)
        tokens = "".join(
            (payload or {}).get("content", "")
            for name, payload in events
            if name == "token"
        )
        self.assertTrue(tokens.strip())
        done = next(payload for name, payload in events if name == "done")
        self.assertTrue(done["success"])
        self.assertEqual(done["provider"], "gemini")
        self.assertIn(done["model"], model_chain())
        self.assertEqual(
            done["assistant_message"]["content"].strip(),
            tokens.strip(),
        )

    # -- Agent Core and unified workflow ---------------------------------
    def test_agent_orchestrator_gemini_run(self):
        orchestrator = AgentOrchestrator()
        payload = orchestrator.run(
            user=self.user,
            conversation_id=self.conversation.id,
            message=(
                "Explain in one short sentence what a Python list is."
            ),
            requested_model="gemini",
            allow_approval=False,
        )
        self.assertTrue(payload["success"])
        self.assertTrue(payload["agent_mode"])
        self.assertEqual(payload["provider"], "gemini")
        self.assertIn(payload["model_name"], model_chain())
        self.assertTrue(payload["answer"].strip())

    def test_agent_orchestrator_gemini_stream(self):
        orchestrator = AgentOrchestrator()
        events = list(
            orchestrator.stream(
                user=self.user,
                conversation_id=self.conversation.id,
                message="Reply with one short word.",
                requested_model="gemini",
                allow_approval=False,
            )
        )
        names = [name for name, _ in events]
        self.assertIn("start", names)
        self.assertIn("token", names)
        self.assertIn("done", names)
        self.assertNotIn("error", names)
        tokens = "".join(
            (payload or {}).get("content", "")
            for name, payload in events
            if name == "token"
        )
        self.assertTrue(tokens.strip())
        done = next(payload for name, payload in events if name == "done")
        self.assertTrue(done["success"])
        self.assertEqual(done["provider"], "gemini")
        self.assertIn(done["model"], model_chain())
        self.assertTrue(
            done["assistant_message"]["content"].strip()
        )

    def test_unified_workflow_bounded_gemini_run(self):
        def supervisor_factory():
            return AgentSupervisor(
                max_agents=2,
                max_agent_retries=0,
                max_concurrency=1,
                agent_timeout_seconds=90,
                correction_rounds=0,
                evidence_requests=0,
                adaptive=False,
            )

        service = UnifiedWorkflowService(
            supervisor_factory=supervisor_factory
        )
        # The free-tier API occasionally returns transient 5xx errors across
        # models. Retry the whole bounded run once so the test verifies the
        # workflow wiring rather than provider uptime.
        result = None
        for attempt in range(2):
            result = service.run(
                user_id=self.user.id,
                conversation_id=self.conversation.id,
                message="analyze a dataset and explain python code",
                requested_model="gemini",
                task_id=f"live_gemini_workflow_{attempt}",
            )
            if result.get("success"):
                break

        self.assertTrue(result["success"], result.get("error"))
        self.assertTrue(result["answer"].strip())
        self.assertIn("data", result["agents"])
        self.assertIn("coding", result["agents"])
        completed = [
            step for step in result["steps"]
            if step.get("status") == "completed"
        ]
        self.assertTrue(completed)
        self.assertTrue(
            all(step.get("status") != "failed" for step in result["steps"]),
            result["steps"],
        )

    # -- Error handling ---------------------------------------------------
    def test_unavailable_model_error_is_sanitized_against_live_gemini(self):
        api_key = self.app.config.get("GEMINI_API_KEY")
        self.assertTrue(api_key)
        self.app.config["GEMINI_MODEL"] = (
            "definitely-not-a-live-gemini-model"
        )
        self.app.config["GEMINI_FALLBACK_MODELS"] = []

        with self.assertLogs(
            "app.services.gemini_service", level="WARNING"
        ) as logs:
            with self.assertRaises(GeminiProviderError) as raised:
                GeminiService.generate_response("hello")

        message = str(raised.exception)
        self.assertEqual(message, "Gemini is temporarily unavailable.")
        self.assertNotIn(api_key, message)
        output = "\n".join(logs.output)
        self.assertNotIn(api_key, output)
        self.assertNotIn("404", output)
        self.assertNotIn("NOT_FOUND", output)

    def test_simulated_auth_quota_timeout_errors_are_sanitized(self):
        api_key = self.app.config.get("GEMINI_API_KEY") or "test-key"
        raw_errors = [
            RuntimeError(
                "401 UNAUTHENTICATED API key "
                f"{api_key} Authorization: Bearer raw-auth-header"
            ),
            RuntimeError(
                f"429 RESOURCE_EXHAUSTED quota {api_key}"
            ),
            TimeoutError(
                "request timed out Authorization: Bearer "
                f"raw-auth-header {api_key}"
            ),
        ]

        for raw_error in raw_errors:
            class FailingModels:
                def generate_content(self, **kwargs):
                    raise raw_error

                def generate_content_stream(self, **kwargs):
                    raise raw_error

            fake_client = SimpleNamespace(models=FailingModels())
            with patch(
                "app.services.gemini_service.create_client",
                return_value=fake_client,
            ):
                with self.assertLogs(
                    "app.services.gemini_service", level="WARNING"
                ) as logs:
                    with self.assertRaises(
                        GeminiProviderError
                    ) as raised:
                        GeminiService.generate_response("hello")
                    with self.assertRaises(
                        GeminiProviderError
                    ) as raised_stream:
                        list(GeminiService.stream_response("hello"))
            self.assertEqual(
                str(raised.exception),
                "Gemini is temporarily unavailable.",
            )
            self.assertEqual(
                str(raised_stream.exception),
                "Gemini is temporarily unavailable.",
            )
            output = "\n".join(logs.output)
            for text in (
                str(raised.exception),
                str(raised_stream.exception),
                output,
            ):
                self.assertNotIn(api_key, text)
                self.assertNotIn("raw-auth-header", text)
                self.assertNotIn("UNAUTHENTICATED", text)
                self.assertNotIn("RESOURCE_EXHAUSTED", text)

            service = ChatResponseService()
            with patch(
                "app.services.chat_response_service.create_client",
                return_value=fake_client,
            ):
                with self.assertLogs(
                    "app.services.chat_response_service",
                    level="WARNING",
                ) as logs:
                    self.assertEqual(service.ask_gemini("hello"), "")
                    with self.assertRaises(
                        GeminiProviderError
                    ) as raised_stream:
                        list(service.stream_gemini("hello"))
            self.assertEqual(
                str(raised_stream.exception),
                "Gemini is temporarily unavailable.",
            )
            output = "\n".join(logs.output)
            self.assertNotIn(api_key, output)
            self.assertNotIn("raw-auth-header", output)

        # A simulated auth failure through the HTTP API stays sanitized.
        auth_error = raw_errors[0]

        class ApiFailingModels:
            def generate_content(self, **kwargs):
                raise auth_error

        fake_api_client = SimpleNamespace(models=ApiFailingModels())
        with patch(
            "app.services.gemini_service.create_client",
            return_value=fake_api_client,
        ):
            with self.assertLogs("app", level="WARNING") as logs:
                response = self.client.post(
                    "/api/chat",
                    headers=self.headers,
                    json={
                        "conversation_id": self.conversation.id,
                        "message": "Hello there",
                        "mode": "cloud",
                        "stream": False,
                    },
                )
        self.assertEqual(response.status_code, 503)
        payload = response.get_json()
        self.assertFalse(payload["success"])
        self.assertEqual(
            payload["message"], "Gemini is temporarily unavailable."
        )
        body = response.get_data(as_text=True)
        log_output = "\n".join(logs.output)
        for text in (body, log_output):
            self.assertNotIn(api_key, text)
            self.assertNotIn("raw-auth-header", text)
            self.assertNotIn("UNAUTHENTICATED", text)


@unittest.skipUnless(RUN_LIVE_GEMINI_TESTS, LIVE_SKIP_REASON)
class LiveExplicitLocalIsolationTests(unittest.TestCase):
    """Explicit local requests must stay on Ollama even when Gemini exists."""

    @classmethod
    def setUpClass(cls):
        cls.gemini_guard = [
            patch(
                "app.services.gemini_service.GeminiService.generate_response",
                side_effect=AssertionError(
                    "Gemini was called for an explicit local request"
                ),
            ),
            patch(
                "app.services.gemini_service.GeminiService.stream_response",
                side_effect=AssertionError(
                    "Gemini was called for an explicit local request"
                ),
            ),
            patch(
                "app.services.gemini_search_service.GeminiSearchService.generate_response",
                side_effect=AssertionError(
                    "Gemini search was called for an explicit local request"
                ),
            ),
            patch(
                "app.services.research_service.ResearchService.research",
                side_effect=AssertionError(
                    "Research was called for an explicit local request"
                ),
            ),
            patch(
                "app.services.chat_response_service.ChatResponseService.ask_gemini",
                side_effect=AssertionError(
                    "Gemini was called for an explicit local request"
                ),
            ),
            patch(
                "app.services.chat_response_service.ChatResponseService.stream_gemini",
                side_effect=AssertionError(
                    "Gemini was called for an explicit local request"
                ),
            ),
            patch(
                "google.genai.Client",
                side_effect=AssertionError(
                    "Gemini client was created for an explicit local request"
                ),
            ),
        ]
        for guard in cls.gemini_guard:
            guard.start()

    @classmethod
    def tearDownClass(cls):
        for guard in reversed(cls.gemini_guard):
            guard.stop()

    def setUp(self):
        self.app = create_app()
        self.app.config.update(
            TESTING=True,
            SQLALCHEMY_DATABASE_URI="sqlite:///:memory:",
            JWT_SECRET_KEY="test-jwt-secret-key-for-unit-tests",
            SECRET_KEY="test-secret-key",
            OLLAMA_ENABLED=True,
            GEMINI_ENABLED=True,
        )
        self.ctx = self.app.app_context()
        self.ctx.push()

    def tearDown(self):
        self.ctx.pop()

    def test_explicit_local_stays_on_ollama(self):
        service = ChatResponseService()
        answer, provider = service.generate(
            "Reply with one short word.", provider="local"
        )
        self.assertEqual(provider, "ollama")
        self.assertTrue(answer.strip())

        routed = UnifiedAIRouter.generate(
            "Reply with one short word.", "local"
        )
        self.assertEqual(routed["provider"], "ollama")
        self.assertTrue(routed["answer"].strip())


if __name__ == "__main__":
    unittest.main()
