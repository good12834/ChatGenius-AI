"""Opt-in live integration tests against a real local Ollama server.

Run with::

    RUN_LIVE_OLLAMA_TESTS=1 python -m pytest tests/test_live_ollama.py -q

The default backend suite skips this module so it remains offline and fast.
Gemini is deliberately patched to fail in every live test: explicit local
requests must never fall through to the cloud provider.
"""

import json
import math
import os
import sys
import unittest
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
from app.models import AIModel, Conversation, Message, User  # noqa: E402
from app.orchestration.unified_workflow_service import (  # noqa: E402
    UnifiedWorkflowService,
)
from app.services import embedding_service, ollama_service  # noqa: E402
from app.services.chat_response_service import ChatResponseService  # noqa: E402

RUN_LIVE_OLLAMA_TESTS = os.getenv(
    "RUN_LIVE_OLLAMA_TESTS", ""
).strip().lower() in ("1", "true", "yes", "on")

LIVE_SKIP_REASON = (
    "Live Ollama tests are opt-in; set RUN_LIVE_OLLAMA_TESTS=1 to run."
)


def _model_installed(models, model_name):
    names = {item["name"] for item in models}
    if model_name in names:
        return True
    if ":" not in model_name and f"{model_name}:latest" in names:
        return True
    return False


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


@unittest.skipUnless(RUN_LIVE_OLLAMA_TESTS, LIVE_SKIP_REASON)
class LiveOllamaTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.gemini_guard = [
            patch(
                "app.services.gemini_service.GeminiService.generate_response",
                side_effect=AssertionError("Gemini was called for a local request"),
            ),
            patch(
                "app.services.gemini_service.GeminiService.stream_response",
                side_effect=AssertionError("Gemini was called for a local request"),
            ),
            patch(
                "app.services.gemini_search_service.GeminiSearchService.generate_response",
                side_effect=AssertionError("Gemini search was called for a local request"),
            ),
            patch(
                "app.services.research_service.ResearchService.research",
                side_effect=AssertionError("Research was called for a local request"),
            ),
            patch(
                "app.services.chat_response_service.ChatResponseService.ask_gemini",
                side_effect=AssertionError("Gemini was called for a local request"),
            ),
            patch(
                "app.services.chat_response_service.ChatResponseService.stream_gemini",
                side_effect=AssertionError("Gemini was called for a local request"),
            ),
            patch(
                "google.genai.Client",
                side_effect=AssertionError("Gemini client was created for a local request"),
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
            # Keep the cloud provider enabled so local requests are proven
            # to stay local even when Gemini is available.
            GEMINI_ENABLED=True,
            AGENT_ADAPTIVE_PLANNING=False,
            AGENT_CORRECTION_ROUNDS=0,
            AGENT_EVIDENCE_REQUESTS=0,
            AGENT_MAX_AGENT_RETRIES=0,
        )
        self.ctx = self.app.app_context()
        self.ctx.push()
        db.drop_all()
        db.create_all()

        self.chat_model = self.app.config["OLLAMA_DEFAULT_MODEL"]
        self.embedding_model = self.app.config["OLLAMA_EMBEDDING_MODEL"]
        self.vision_model = (
            self.app.config.get("OLLAMA_VISION_MODEL")
            or self.app.config.get("OLLAMA_DEFAULT_IMAGE_MODEL")
        )

        self.user = User(
            name="live-tester",
            email="live-tester@example.com",
            password_hash="hashed",
            is_active=True,
        )
        db.session.add(self.user)
        db.session.commit()
        self.conversation = Conversation(
            user_id=self.user.id,
            title="Live Ollama test",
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

    def _assistant_messages(self):
        return (
            Message.query.filter_by(
                conversation_id=self.conversation.id,
                role="assistant",
            )
            .order_by(Message.id.asc())
            .all()
        )

    # -- Connectivity and model inventory --------------------------------
    def test_connectivity_and_configured_chat_and_embedding_models(self):
        connection = ollama_service.check_ollama_connection()
        self.assertTrue(connection["connected"], connection)
        models = ollama_service.get_available_models()
        self.assertTrue(models)
        self.assertTrue(
            _model_installed(models, self.chat_model),
            f"Configured chat model {self.chat_model!r} is not installed: "
            f"{[item['name'] for item in models]}",
        )
        self.assertTrue(
            _model_installed(models, self.embedding_model),
            f"Configured embedding model {self.embedding_model!r} is not "
            f"installed: {[item['name'] for item in models]}",
        )

    def test_configured_vision_model_diagnostic(self):
        models = ollama_service.get_available_models()
        if not _model_installed(models, self.vision_model):
            self.skipTest(
                f"Configured Ollama vision model {self.vision_model!r} is not "
                "installed locally; vision live validation remains pending."
            )
        self.assertTrue(_model_installed(models, self.vision_model))

    # -- Service and router paths ----------------------------------------
    def test_ollama_service_and_unified_router_local(self):
        prompt = "Reply with one short word."

        direct = ollama_service.OllamaService.generate_response(prompt)
        self.assertTrue(direct["success"])
        self.assertEqual(direct["provider"], "ollama")
        self.assertEqual(direct["model"], self.chat_model)
        self.assertTrue(direct["answer"].strip())

        routed = UnifiedAIRouter.generate(prompt, "local")
        self.assertEqual(routed["provider"], "ollama")
        self.assertEqual(routed["model"], self.chat_model)
        self.assertEqual(routed["classification"]["provider"], "ollama")
        self.assertTrue(routed["answer"].strip())

        overridden = UnifiedAIRouter.generate(prompt, self.chat_model)
        self.assertEqual(overridden["provider"], "ollama")
        self.assertEqual(overridden["model"], self.chat_model)
        self.assertTrue(overridden["answer"].strip())

    def test_provider_runtime_local_route_messages_and_stream(self):
        runtime = ProviderRuntime()
        route = runtime.resolve_route("hello", "local")
        self.assertEqual(route.mode, "local")
        self.assertEqual(route.provider, "ollama")
        self.assertEqual(route.model_name, self.chat_model)

        messages = [
            {"role": "user", "content": "Reply with one short word."}
        ]
        generated = runtime.generate_messages(
            messages, provider="ollama", model=route.model_name
        )
        self.assertEqual(generated["provider"], "ollama")
        self.assertEqual(generated["model"], self.chat_model)
        self.assertTrue(generated["content"].strip())

        streamed = "".join(
            runtime.stream_messages(
                messages, provider="ollama", model=route.model_name
            )
        )
        self.assertTrue(streamed.strip())

    def test_embeddings_live(self):
        single = embedding_service.create_embedding("local embedding test")
        self.assertGreater(len(single), 0)
        self.assertTrue(
            all(isinstance(value, (int, float)) and math.isfinite(value)
                for value in single)
        )

        batch = embedding_service.create_embeddings(["alpha", "beta"])
        self.assertEqual(len(batch), 2)
        self.assertEqual(len(batch[0]), len(single))
        self.assertEqual(len(batch[1]), len(single))

    def test_chat_response_service_live_local(self):
        service = ChatResponseService()
        self.assertEqual(
            service.ollama_url,
            str(self.app.config["OLLAMA_BASE_URL"]).rstrip("/"),
        )
        self.assertEqual(service.ollama_model, self.chat_model)

        answer, provider = service.generate(
            "Reply with one short word.", provider="local"
        )
        self.assertEqual(provider, "ollama")
        self.assertTrue(answer.strip())

        selected_provider, generator = service.stream_generate(
            "Reply with one short word.", provider="local"
        )
        self.assertEqual(selected_provider, "ollama")
        self.assertTrue("".join(generator).strip())

    # -- HTTP API paths ---------------------------------------------------
    def test_unified_chat_api_local_non_stream_and_stream(self):
        response = self.client.post(
            "/api/chat",
            headers=self.headers,
            json={
                "conversation_id": self.conversation.id,
                "message": "Reply with one short word.",
                "mode": "local",
                "stream": False,
            },
        )
        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertTrue(payload["success"])
        self.assertEqual(payload["provider"], "ollama")
        self.assertEqual(payload["model_name"], self.chat_model)
        self.assertTrue(
            payload["assistant_message"]["content"].strip()
        )

        response = self.client.post(
            "/api/chat",
            headers=self.headers,
            json={
                "conversation_id": self.conversation.id,
                "message": "Reply with one short word.",
                "mode": "local",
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
        self.assertEqual(done["provider"], "ollama")
        self.assertEqual(done["model"], self.chat_model)
        self.assertEqual(
            done["assistant_message"]["content"].strip(),
            tokens.strip(),
        )

    def test_legacy_chat_stream_api_live_local(self):
        db.session.add(
            AIModel(
                name="Live configured model",
                model_key=self.chat_model,
                provider="ollama",
                is_active=True,
            )
        )
        db.session.commit()

        response = self.client.post(
            "/api/chat/stream",
            headers=self.headers,
            json={
                "conversation_id": self.conversation.id,
                "content": "Reply with one short word.",
                "model": self.chat_model,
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
        self.assertEqual(
            done["assistant_message"]["content"].strip(),
            tokens.strip(),
        )

    # -- Agent Core and unified workflow ---------------------------------
    def test_agent_core_local_run(self):
        orchestrator = AgentOrchestrator()
        payload = orchestrator.run(
            user=self.user,
            conversation_id=self.conversation.id,
            message="Explain in one short sentence what a Python list is.",
            requested_model="ollama",
            allow_approval=False,
        )
        self.assertTrue(payload["success"])
        self.assertTrue(payload["agent_mode"])
        self.assertEqual(payload["provider"], "ollama")
        self.assertEqual(payload["model_name"], self.chat_model)
        self.assertTrue(payload["answer"].strip())

    def test_unified_workflow_bounded_local_run(self):
        def supervisor_factory():
            return AgentSupervisor(
                max_agents=2,
                max_agent_retries=0,
                max_concurrency=1,
                correction_rounds=0,
                evidence_requests=0,
                adaptive=False,
            )

        service = UnifiedWorkflowService(
            supervisor_factory=supervisor_factory
        )
        result = service.run(
            user_id=self.user.id,
            conversation_id=self.conversation.id,
            message=(
                "local only: analyze a dataset and explain python code"
            ),
            task_id="live_ollama_workflow_1",
        )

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
    def test_missing_model_error_is_sanitized_against_live_server(self):
        self.app.config["OLLAMA_DEFAULT_MODEL"] = (
            "definitely-not-installed:latest"
        )
        with self.assertRaises(RuntimeError) as raised:
            ollama_service.OllamaService.generate_response("hello")
        message = str(raised.exception)
        self.assertIn("selected model is installed", message)
        self.assertNotIn("try pulling", message.lower())
        self.assertNotIn("definitely-not-installed", message)


if __name__ == "__main__":
    unittest.main()
