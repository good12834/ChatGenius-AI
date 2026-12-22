import os
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import httpx
from flask_jwt_extended import create_access_token
from ollama import ResponseError

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from config import Config  # noqa: E402

Config.SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
Config.JWT_SECRET_KEY = "test-jwt-secret-key-for-unit-tests"
Config.SECRET_KEY = "test-secret-key"

from app import create_app  # noqa: E402
from app.agents.ai_router import UnifiedAIRouter  # noqa: E402
from app.agents.multi_agent.agent_context import AgentContext  # noqa: E402
from app.agents.provider_runtime import ProviderRuntime  # noqa: E402
from app.agents.multi_agent.specialized.data_agent import DataAgent  # noqa: E402
from app.agents.multi_agent.specialized.document_agent import (  # noqa: E402
    DocumentAgent,
)
from app.agents.multi_agent.specialized.knowledge_agent import (  # noqa: E402
    KnowledgeAgent,
)
from app.agents.multi_agent.specialized.memory_agent import MemoryAgent  # noqa: E402
from app.extensions import db  # noqa: E402
from app.models import Conversation, Message, User  # noqa: E402
from app.services import ollama_service  # noqa: E402
from app.services.chat_orchestrator import ChatOrchestrator  # noqa: E402
from app.services.chat_response_service import ChatResponseService  # noqa: E402
from app.services.gemini_search_service import GeminiSearchService  # noqa: E402
from app.services.gemini_service import (  # noqa: E402
    GeminiProviderError,
    GeminiService,
    create_client,
)
from app.services.research_service import ResearchService  # noqa: E402


class FakeStreamResponse:
    status_code = 200

    def __init__(self, lines):
        self.lines = list(lines)
        self.closed = False
        self.consumed = 0

    def raise_for_status(self):
        return None

    def iter_lines(self):
        for line in self.lines:
            self.consumed += 1
            yield line

    def close(self):
        self.closed = True


class ProviderPathTestCase(unittest.TestCase):
    def setUp(self):
        self.app = create_app()
        self.app.config.update(
            TESTING=True,
            SQLALCHEMY_DATABASE_URI="sqlite:///:memory:",
            JWT_SECRET_KEY="test-jwt-secret-key-for-unit-tests",
            SECRET_KEY="test-secret-key",
            OLLAMA_ENABLED=True,
            GEMINI_ENABLED=True,
            OLLAMA_BASE_URL="http://127.0.0.1:9999",
            OLLAMA_HOST="http://127.0.0.1:9998",
            OLLAMA_DEFAULT_MODEL="configured-chat-model",
            OLLAMA_DEFAULT_CHAT_MODEL="configured-chat-model",
            OLLAMA_CONTEXT_LENGTH=1024,
            AI_REQUEST_TIMEOUT=42,
            GEMINI_MODEL="configured-gemini-model",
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
            title="Provider path test",
        )
        db.session.add(self.conversation)
        db.session.commit()

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        self.ctx.pop()

    def test_chat_response_service_uses_app_config(self):
        service = ChatResponseService()
        self.assertEqual(service.ollama_url, "http://127.0.0.1:9999")
        self.assertEqual(service.ollama_model, "configured-chat-model")
        self.assertEqual(service.ollama_context_length, 1024)
        self.assertEqual(service.ollama_timeout, 42)
        self.assertEqual(service.gemini_model, "configured-gemini-model")

    def test_ask_ollama_sends_configured_model_and_options(self):
        service = ChatResponseService()
        response = SimpleNamespace(
            status_code=200,
            json=lambda: {"message": {"content": "pong"}},
        )
        with patch(
            "app.services.chat_response_service.requests.post",
            return_value=response,
        ) as post:
            answer = service.ask_ollama(
                "hello",
                history=[
                    {"role": "system", "content": "ignored"},
                    {"role": "user", "content": "previous"},
                ],
            )

        self.assertEqual(answer, "pong")
        args, kwargs = post.call_args
        self.assertEqual(args[0], "http://127.0.0.1:9999/api/chat")
        self.assertEqual(kwargs["json"]["model"], "configured-chat-model")
        self.assertFalse(kwargs["json"]["stream"])
        self.assertEqual(kwargs["json"]["options"], {"num_ctx": 1024})
        self.assertEqual(
            kwargs["json"]["messages"],
            [
                {"role": "user", "content": "previous"},
                {"role": "user", "content": "hello"},
            ],
        )
        self.assertEqual(kwargs["timeout"], 42)

    def test_ask_ollama_returns_empty_on_provider_error(self):
        service = ChatResponseService()
        with patch(
            "app.services.chat_response_service.requests.post",
            side_effect=RuntimeError("raw provider failure"),
        ):
            self.assertEqual(service.ask_ollama("hello"), "")

        failed = SimpleNamespace(status_code=500, text="raw provider failure")
        with patch(
            "app.services.chat_response_service.requests.post",
            return_value=failed,
        ):
            self.assertEqual(service.ask_ollama("hello"), "")

    def test_stream_ollama_parses_native_ndjson_and_stops_on_done(self):
        service = ChatResponseService()
        fake = FakeStreamResponse([
            b'{"message":{"content":"Hel"},"done":false}',
            b'{"message":{"content":"lo"},"done":true}',
            b'{"message":{"content":"ignored"},"done":false}',
        ])
        with patch(
            "app.services.chat_response_service.requests.post",
            return_value=fake,
        ) as post:
            chunks = list(service.stream_ollama("hi"))

        self.assertEqual(chunks, ["Hel", "lo"])
        self.assertTrue(fake.closed)
        self.assertEqual(fake.consumed, 2)
        args, kwargs = post.call_args
        self.assertEqual(args[0], "http://127.0.0.1:9999/api/chat")
        self.assertTrue(kwargs["json"]["stream"])
        self.assertEqual(kwargs["json"]["model"], "configured-chat-model")
        self.assertEqual(kwargs["json"]["options"], {"num_ctx": 1024})

    def test_stream_ollama_accepts_sse_framed_lines(self):
        service = ChatResponseService()
        fake = FakeStreamResponse([
            b'data: {"message":{"content":"A"},"done":false}',
            b'data: {"message":{"content":"B"},"done":true}',
        ])
        with patch(
            "app.services.chat_response_service.requests.post",
            return_value=fake,
        ):
            self.assertEqual("".join(service.stream_ollama("hi")), "AB")

    def test_local_generation_never_calls_gemini(self):
        service = ChatResponseService()
        with patch.object(
            service, "ask_ollama", return_value="local answer"
        ), patch.object(service, "ask_gemini") as gemini:
            answer, provider = service.generate("hello", provider="local")

        self.assertEqual((answer, provider), ("local answer", "ollama"))
        gemini.assert_not_called()

    def test_stream_generate_local_uses_ollama_only(self):
        service = ChatResponseService()
        with patch.object(
            service, "stream_ollama", return_value=iter(["local"])
        ), patch.object(service, "stream_gemini") as gemini:
            provider, generator = service.stream_generate(
                "hello", provider="local"
            )
            chunks = list(generator)

        self.assertEqual(provider, "ollama")
        self.assertEqual(chunks, ["local"])
        gemini.assert_not_called()

    def test_chat_orchestrator_stream_generates_and_streams_once(self):
        generated = SimpleNamespace(
            message=SimpleNamespace(content="The final answer.")
        )
        stream_calls = []

        def fake_stream(**kwargs):
            stream_calls.append(kwargs)
            yield "The "
            yield "final "
            yield "answer."

        with patch.object(
            ollama_service.client, "chat", return_value=generated
        ) as chat, patch(
            "app.services.ollama_service.stream_response",
            side_effect=fake_stream,
        ):
            events = list(
                ChatOrchestrator.stream(
                    user=self.user,
                    conversation_id=self.conversation.id,
                    message="Tell me something about lists.",
                    requested_model="local",
                )
            )

        self.assertEqual(chat.call_count, 1)
        self.assertEqual(len(stream_calls), 1)
        tokens = "".join(
            payload["content"]
            for name, payload in events
            if name == "token"
        )
        self.assertEqual(tokens, "The final answer.")
        self.assertIn("loop_iteration", [name for name, _ in events])
        self.assertEqual(events[-1][0], "done")
        self.assertTrue(events[-1][1]["success"])
        self.assertEqual(
            events[-1][1]["assistant_message"]["content"],
            "The final answer.",
        )

        saved = (
            Message.query.filter_by(
                conversation_id=self.conversation.id,
                role="assistant",
            )
            .order_by(Message.id.desc())
            .first()
        )
        self.assertIsNotNone(saved)
        self.assertEqual(saved.content, "The final answer.")

    def test_chat_orchestrator_stream_emits_fallback_tokens(self):
        generated = SimpleNamespace(
            message=SimpleNamespace(content="Fallback answer.")
        )
        with patch.object(
            ollama_service.client, "chat", return_value=generated
        ), patch(
            "app.services.ollama_service.stream_response",
            return_value=iter([]),
        ):
            events = list(
                ChatOrchestrator.stream(
                    user=self.user,
                    conversation_id=self.conversation.id,
                    message="Tell me something about lists.",
                    requested_model="local",
                )
            )

        tokens = "".join(
            payload["content"]
            for name, payload in events
            if name == "token"
        )
        self.assertEqual(tokens.strip(), "Fallback answer.")
        self.assertEqual(
            events[-1][1]["assistant_message"]["content"],
            "Fallback answer.",
        )


class OllamaErrorSanitizationTests(unittest.TestCase):
    def setUp(self):
        self.app = create_app()
        self.app.config.update(
            TESTING=True,
            SQLALCHEMY_DATABASE_URI="sqlite:///:memory:",
            OLLAMA_ENABLED=True,
            OLLAMA_HOST="http://127.0.0.1:9997",
            OLLAMA_DEFAULT_MODEL="missing-model:latest",
            AI_REQUEST_TIMEOUT=5,
        )
        self.ctx = self.app.app_context()
        self.ctx.push()

    def tearDown(self):
        self.ctx.pop()

    def test_missing_model_error_is_sanitized(self):
        with patch("app.services.ollama_service.Client") as client_cls:
            client_cls.return_value.chat.side_effect = ResponseError(
                "raw model 'secret-model' not found, try pulling it first"
            )
            with self.assertRaises(RuntimeError) as raised:
                ollama_service.OllamaService.generate_response("hello")

        message = str(raised.exception)
        self.assertIn("selected model is installed", message)
        self.assertNotIn("secret-model", message)
        self.assertNotIn("raw model", message)

    def test_connection_error_is_sanitized(self):
        with patch("app.services.ollama_service.Client") as client_cls:
            client_cls.return_value.chat.side_effect = httpx.ConnectError(
                "raw connection detail"
            )
            with self.assertRaises(RuntimeError) as raised:
                ollama_service.OllamaService.generate_response("hello")

        message = str(raised.exception)
        self.assertIn("Could not connect to Ollama", message)
        self.assertNotIn("raw connection detail", message)

    def test_request_error_is_sanitized(self):
        with patch("app.services.ollama_service.Client") as client_cls:
            client_cls.return_value.chat.side_effect = httpx.RequestError(
                "raw request detail"
            )
            with self.assertRaises(RuntimeError) as raised:
                ollama_service.OllamaService.generate_response("hello")

        message = str(raised.exception)
        self.assertIn("Ollama request failed", message)
        self.assertNotIn("raw request detail", message)


class GeminiProviderPathTests(unittest.TestCase):
    def setUp(self):
        self.app = create_app()
        self.app.config.update(
            TESTING=True,
            SQLALCHEMY_DATABASE_URI="sqlite:///:memory:",
            JWT_SECRET_KEY="test-jwt-secret-key-for-unit-tests",
            SECRET_KEY="test-secret-key",
            GEMINI_ENABLED=True,
            GEMINI_API_KEY="AIzaFAKE_SECRET_KEY",
            GEMINI_MODEL="configured-gemini-model",
            GEMINI_FALLBACK_MODELS=[],
            GEMINI_TIMEOUT_MS=12345,
            GEMINI_CACHE_TTL_MS=0,
            OLLAMA_DEFAULT_MODEL="configured-chat-model",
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
            user_id=self.user.id, title="Gemini provider test"
        )
        db.session.add(self.conversation)
        db.session.commit()

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        self.ctx.pop()

    def test_chat_response_service_gemini_uses_app_config_and_client(self):
        captured = {}

        class FakeModels:
            def generate_content(self, **kwargs):
                captured["generate"] = kwargs
                return SimpleNamespace(text="gemini answer")

            def generate_content_stream(self, **kwargs):
                captured["stream"] = kwargs
                yield SimpleNamespace(text="gem")
                yield SimpleNamespace(text="ini")

        fake_client = SimpleNamespace(models=FakeModels())
        service = ChatResponseService()
        self.assertEqual(service.gemini_api_key, "AIzaFAKE_SECRET_KEY")
        self.assertEqual(service.gemini_model, "configured-gemini-model")
        self.assertEqual(service.gemini_timeout_ms, 12345)

        with patch(
            "app.services.chat_response_service.create_client",
            return_value=fake_client,
        ) as create_client:
            self.assertEqual(service.ask_gemini("hello"), "gemini answer")
            self.assertEqual("".join(service.stream_gemini("hello")), "gemini")

        self.assertEqual(create_client.call_count, 2)
        create_client.assert_any_call("AIzaFAKE_SECRET_KEY", 12345)
        self.assertEqual(
            captured["generate"]["model"], "configured-gemini-model"
        )
        self.assertEqual(
            captured["stream"]["model"], "configured-gemini-model"
        )

    def test_chat_response_service_gemini_errors_are_sanitized(self):
        service = ChatResponseService()
        raw_error = RuntimeError(
            "401 UNAUTHENTICATED raw provider AIzaFAKE_SECRET_KEY"
        )
        with patch(
            "app.services.chat_response_service.create_client",
            side_effect=raw_error,
        ):
            with self.assertLogs(
                "app.services.chat_response_service", level="WARNING"
            ) as logs:
                self.assertEqual(service.ask_gemini("hello"), "")
            self.assertNotIn(
                "AIzaFAKE_SECRET_KEY", "\n".join(logs.output)
            )
            with self.assertLogs(
                "app.services.chat_response_service", level="WARNING"
            ) as logs:
                with self.assertRaises(GeminiProviderError) as raised:
                    list(service.stream_gemini("hello"))
            self.assertNotIn(
                "AIzaFAKE_SECRET_KEY", "\n".join(logs.output)
            )

        self.assertEqual(
            str(raised.exception), "Gemini is temporarily unavailable."
        )
        self.assertNotIn("AIzaFAKE_SECRET_KEY", str(raised.exception))

        class FailingStream:
            def __iter__(self):
                yield SimpleNamespace(text="partial")
                raise RuntimeError("raw AIzaFAKE_SECRET_KEY")

        fake_client = SimpleNamespace(
            models=SimpleNamespace(
                generate_content_stream=lambda **kwargs: FailingStream()
            )
        )
        with patch(
            "app.services.chat_response_service.create_client",
            return_value=fake_client,
        ):
            with self.assertLogs(
                "app.services.chat_response_service", level="WARNING"
            ) as logs:
                with self.assertRaises(GeminiProviderError) as raised:
                    list(service.stream_gemini("hello"))
        self.assertEqual(
            str(raised.exception), "Gemini stream was interrupted."
        )
        self.assertNotIn("AIzaFAKE_SECRET_KEY", "\n".join(logs.output))

    def test_missing_gemini_key_is_sanitized(self):
        self.app.config["GEMINI_API_KEY"] = ""
        service = ChatResponseService()
        self.assertEqual(service.ask_gemini("hello"), "")
        with self.assertRaises(RuntimeError) as raised:
            list(service.stream_gemini("hello"))
        self.assertEqual(
            str(raised.exception), "Gemini API key is not configured."
        )
        with self.assertRaises(RuntimeError) as raised:
            GeminiService.generate_response("hello")
        self.assertEqual(
            str(raised.exception), "Gemini API key is not configured."
        )
        with self.assertRaises(RuntimeError) as raised:
            list(GeminiService.stream_response("hello"))
        self.assertEqual(
            str(raised.exception), "Gemini API key is not configured."
        )

    def test_gemini_service_errors_are_sanitized_without_logging_key(self):
        class FailingModels:
            def generate_content(self, **kwargs):
                raise RuntimeError(
                    "401 UNAUTHENTICATED raw provider AIzaFAKE_SECRET_KEY"
                )

            def generate_content_stream(self, **kwargs):
                raise RuntimeError(
                    "429 RESOURCE_EXHAUSTED AIzaFAKE_SECRET_KEY"
                )

        fake_client = SimpleNamespace(models=FailingModels())
        with patch(
            "app.services.gemini_service.create_client",
            return_value=fake_client,
        ):
            with self.assertLogs(
                "app.services.gemini_service", level="WARNING"
            ) as logs:
                with self.assertRaises(GeminiProviderError) as raised:
                    GeminiService.generate_response("hello")
            self.assertNotIn(
                "AIzaFAKE_SECRET_KEY", "\n".join(logs.output)
            )
            self.assertNotIn(
                "UNAUTHENTICATED", "\n".join(logs.output)
            )
            with self.assertLogs(
                "app.services.gemini_service", level="WARNING"
            ) as logs:
                with self.assertRaises(GeminiProviderError) as raised_stream:
                    list(GeminiService.stream_response("hello"))
            self.assertNotIn(
                "AIzaFAKE_SECRET_KEY", "\n".join(logs.output)
            )

        self.assertEqual(
            str(raised.exception), "Gemini is temporarily unavailable."
        )
        self.assertEqual(
            str(raised_stream.exception),
            "Gemini is temporarily unavailable.",
        )
        self.assertNotIn("AIzaFAKE_SECRET_KEY", str(raised.exception))
        self.assertNotIn("AIzaFAKE_SECRET_KEY", str(raised_stream.exception))

    def test_gemini_search_errors_are_sanitized_without_logging_key(self):
        class FailingModels:
            def generate_content(self, **kwargs):
                raise RuntimeError(
                    "429 RESOURCE_EXHAUSTED quota AIzaFAKE_SECRET_KEY"
                )

        fake_client = SimpleNamespace(models=FailingModels())
        with patch(
            "app.services.gemini_search_service.create_client",
            return_value=fake_client,
        ):
            with self.assertLogs(
                "app.services.gemini_search_service", level="WARNING"
            ) as logs:
                with self.assertRaises(GeminiProviderError) as raised:
                    GeminiSearchService.generate_response("latest news")
        self.assertEqual(
            str(raised.exception),
            "Gemini search is temporarily unavailable.",
        )
        output = "\n".join(logs.output)
        self.assertNotIn("AIzaFAKE_SECRET_KEY", output)
        self.assertNotIn("RESOURCE_EXHAUSTED", output)

    def test_unified_chat_cloud_error_returns_sanitized_503(self):
        class FailingModels:
            def generate_content(self, **kwargs):
                raise RuntimeError(
                    "401 UNAUTHENTICATED raw AIzaFAKE_SECRET_KEY"
                )

        fake_client = SimpleNamespace(models=FailingModels())
        headers = {
            "Authorization": "Bearer "
            + create_access_token(identity=str(self.user.id))
        }
        with patch(
            "app.services.gemini_service.create_client",
            return_value=fake_client,
        ):
            with self.assertLogs("app", level="WARNING") as logs:
                response = self.app.test_client().post(
                    "/api/chat",
                    headers=headers,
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
        self.assertNotIn("AIzaFAKE_SECRET_KEY", body)
        self.assertNotIn("UNAUTHENTICATED", body)
        log_output = "\n".join(logs.output)
        self.assertNotIn("AIzaFAKE_SECRET_KEY", log_output)
        self.assertNotIn("UNAUTHENTICATED", log_output)

    def test_gemini_service_fails_over_and_sanitizes_unavailable_model(self):
        self.app.config["GEMINI_MODEL"] = "missing-gemini-model"
        self.app.config["GEMINI_FALLBACK_MODELS"] = ["working-gemini-model"]

        class FakeModels:
            def generate_content(self, **kwargs):
                if kwargs["model"] == "missing-gemini-model":
                    raise RuntimeError(
                        "404 NOT_FOUND model unavailable AIzaFAKE_SECRET_KEY"
                    )
                return SimpleNamespace(text="fallback answer")

        fake_client = SimpleNamespace(models=FakeModels())
        with patch(
            "app.services.gemini_service.create_client",
            return_value=fake_client,
        ):
            with self.assertLogs(
                "app.services.gemini_service", level="WARNING"
            ) as logs:
                result = GeminiService.generate_response("hello")
        self.assertEqual(result["model"], "working-gemini-model")
        self.assertEqual(result["answer"], "fallback answer")
        output = "\n".join(logs.output)
        self.assertNotIn("AIzaFAKE_SECRET_KEY", output)
        self.assertNotIn("NOT_FOUND", output)

        self.app.config["GEMINI_FALLBACK_MODELS"] = []

        class AlwaysMissingModels:
            def generate_content(self, **kwargs):
                raise RuntimeError(
                    "404 NOT_FOUND model unavailable AIzaFAKE_SECRET_KEY"
                )

        fake_client = SimpleNamespace(models=AlwaysMissingModels())
        with patch(
            "app.services.gemini_service.create_client",
            return_value=fake_client,
        ):
            with self.assertLogs(
                "app.services.gemini_service", level="WARNING"
            ) as logs:
                with self.assertRaises(GeminiProviderError) as raised:
                    GeminiService.generate_response("hello")
        self.assertEqual(
            str(raised.exception), "Gemini is temporarily unavailable."
        )
        output = "\n".join(logs.output)
        self.assertNotIn("AIzaFAKE_SECRET_KEY", output)
        self.assertNotIn("NOT_FOUND", output)

    def test_gemini_client_timeout_and_research_errors_are_sanitized(self):
        raw = RuntimeError(
            "timeout Authorization: Bearer raw-header "
            "AIzaFAKE_SECRET_KEY"
        )
        with patch(
            "app.services.gemini_service.create_client", side_effect=raw
        ):
            with self.assertLogs(
                "app.services.gemini_service", level="WARNING"
            ) as logs:
                with self.assertRaises(GeminiProviderError) as raised:
                    GeminiService.generate_response("hello")
                with self.assertRaises(GeminiProviderError) as raised_stream:
                    list(GeminiService.stream_response("hello"))
        self.assertEqual(
            str(raised.exception), "Gemini is temporarily unavailable."
        )
        self.assertEqual(
            str(raised_stream.exception),
            "Gemini is temporarily unavailable.",
        )
        output = "\n".join(logs.output)
        self.assertNotIn("AIzaFAKE_SECRET_KEY", output)
        self.assertNotIn("Authorization", output)

        with patch(
            "app.services.gemini_search_service.create_client",
            side_effect=raw,
        ):
            with self.assertLogs(
                "app.services.gemini_search_service", level="WARNING"
            ) as logs:
                with self.assertRaises(GeminiProviderError) as raised:
                    GeminiSearchService.generate_response("latest news")
        self.assertEqual(
            str(raised.exception),
            "Gemini search is temporarily unavailable.",
        )
        self.assertNotIn("AIzaFAKE_SECRET_KEY", "\n".join(logs.output))
        self.assertNotIn("Authorization", "\n".join(logs.output))

        with patch(
            "app.services.research_service.create_client", side_effect=raw
        ):
            with self.assertLogs(
                "app.services.research_service", level="WARNING"
            ) as logs:
                with self.assertRaises(GeminiProviderError) as raised:
                    ResearchService.research("research this")
        self.assertEqual(
            str(raised.exception),
            "Gemini research is temporarily unavailable.",
        )
        self.assertNotIn("AIzaFAKE_SECRET_KEY", "\n".join(logs.output))
        self.assertNotIn("Authorization", "\n".join(logs.output))

        class FailingModels:
            def generate_content(self, **kwargs):
                raise TimeoutError(
                    "request timed out Authorization: Bearer raw-header "
                    "AIzaFAKE_SECRET_KEY"
                )

            def generate_content_stream(self, **kwargs):
                raise RuntimeError(
                    "429 RESOURCE_EXHAUSTED quota AIzaFAKE_SECRET_KEY"
                )

        fake_client = SimpleNamespace(models=FailingModels())
        with patch(
            "app.services.gemini_service.create_client",
            return_value=fake_client,
        ):
            with self.assertLogs(
                "app.services.gemini_service", level="WARNING"
            ) as logs:
                with self.assertRaises(GeminiProviderError):
                    GeminiService.generate_response("hello")
                with self.assertRaises(GeminiProviderError):
                    list(GeminiService.stream_response("hello"))
        output = "\n".join(logs.output)
        self.assertNotIn("AIzaFAKE_SECRET_KEY", output)
        self.assertNotIn("Authorization", output)
        self.assertNotIn("RESOURCE_EXHAUSTED", output)

    def test_unified_chat_stream_cloud_error_is_sanitized(self):
        class FailingModels:
            def generate_content(self, **kwargs):
                raise RuntimeError(
                    "401 UNAUTHENTICATED raw AIzaFAKE_SECRET_KEY "
                    "Authorization: Bearer raw-header"
                )

        fake_client = SimpleNamespace(models=FailingModels())
        headers = {
            "Authorization": "Bearer "
            + create_access_token(identity=str(self.user.id))
        }
        with patch(
            "app.services.gemini_service.create_client",
            return_value=fake_client,
        ):
            with self.assertLogs("app", level="WARNING") as logs:
                response = self.app.test_client().post(
                    "/api/chat",
                    headers=headers,
                    json={
                        "conversation_id": self.conversation.id,
                        "message": "Hello there",
                        "mode": "cloud",
                        "stream": True,
                    },
                )
                body = response.get_data(as_text=True)

        self.assertEqual(response.status_code, 200)
        self.assertIn("event: error", body)
        self.assertNotIn("AIzaFAKE_SECRET_KEY", body)
        self.assertNotIn("UNAUTHENTICATED", body)
        self.assertNotIn("raw-header", body)
        log_output = "\n".join(logs.output)
        self.assertNotIn("AIzaFAKE_SECRET_KEY", log_output)
        self.assertNotIn("UNAUTHENTICATED", log_output)
        self.assertNotIn("raw-header", log_output)

    def test_gemini_client_bounds_sdk_retries_and_timeout(self):
        with patch("app.services.gemini_service.genai.Client") as client_cls:
            client_cls.return_value = object()
            client = create_client("AIzaFAKE_SECRET_KEY", 12345)

        self.assertIs(client, client_cls.return_value)
        kwargs = client_cls.call_args.kwargs
        self.assertEqual(kwargs["api_key"], "AIzaFAKE_SECRET_KEY")
        self.assertEqual(kwargs["http_options"]["timeout"], 12345)
        self.assertEqual(
            kwargs["http_options"]["retry_options"], {"attempts": 1}
        )
        self.assertNotIn("enterprise", kwargs)

    def test_disabled_gemini_never_silently_switches_explicit_cloud(self):
        self.app.config["GEMINI_ENABLED"] = False
        runtime = ProviderRuntime()

        for selection in ("gemini", "cloud"):
            route = runtime.resolve_route("hello", selection)
            self.assertEqual(route.mode, "cloud")
            self.assertEqual(route.provider, "gemini")

        auto_route = runtime.resolve_route("hello", "auto")
        self.assertEqual(auto_route.mode, "local")
        self.assertEqual(auto_route.provider, "ollama")

        with patch(
            "app.agents.intelligence_router.OllamaService.generate_response",
            side_effect=AssertionError("Ollama called for explicit Gemini"),
        ):
            with self.assertRaises(RuntimeError) as raised:
                UnifiedAIRouter.generate("hello", "gemini")
        self.assertEqual(
            str(raised.exception), "Gemini integration is disabled."
        )

    def test_explicit_provider_routes_stay_on_selected_provider(self):
        runtime = ProviderRuntime()
        gemini_route = runtime.resolve_route("hello", "gemini")
        self.assertEqual(gemini_route.mode, "cloud")
        self.assertEqual(gemini_route.provider, "gemini")
        self.assertEqual(gemini_route.model_name, "configured-gemini-model")

        local_route = runtime.resolve_route("hello", "local")
        self.assertEqual(local_route.mode, "local")
        self.assertEqual(local_route.provider, "ollama")
        self.assertEqual(local_route.model_name, "configured-chat-model")

        gemini_result = {
            "success": True,
            "provider": "gemini",
            "model": "configured-gemini-model",
            "answer": "cloud answer",
        }
        with patch(
            "app.agents.intelligence_router.GeminiService.generate_response",
            return_value=gemini_result,
        ) as gemini, patch(
            "app.agents.intelligence_router.OllamaService.generate_response",
            side_effect=AssertionError("Ollama called for explicit Gemini"),
        ):
            result = UnifiedAIRouter.generate("hello", "gemini")
        self.assertEqual(result["provider"], "gemini")
        self.assertEqual(result["answer"], "cloud answer")
        gemini.assert_called_once()

        local_result = {
            "success": True,
            "provider": "ollama",
            "model": "configured-chat-model",
            "answer": "local answer",
        }
        with patch(
            "app.agents.intelligence_router.GeminiService.generate_response",
            side_effect=AssertionError("Gemini called for explicit local"),
        ), patch(
            "app.agents.intelligence_router.OllamaService.generate_response",
            return_value=local_result,
        ) as ollama:
            result = UnifiedAIRouter.generate("hello", "local")
        self.assertEqual(result["provider"], "ollama")
        self.assertEqual(result["answer"], "local answer")
        ollama.assert_called_once()

    def test_specialized_agents_forward_requested_model(self):
        router_result = {"answer": "ok", "provider": "gemini"}

        with patch.object(
            UnifiedAIRouter, "generate", return_value=router_result
        ) as router:
            result = DataAgent().run(
                AgentContext(
                    user_id=1,
                    message="explain what a dataset is",
                    requested_model="gemini",
                )
            )
        self.assertTrue(result.success)
        self.assertEqual(router.call_args[0][1], "gemini")

        with patch.object(
            UnifiedAIRouter, "generate", return_value=router_result
        ) as router:
            result = DocumentAgent()._answer(
                AgentContext(
                    user_id=1,
                    message="summarize this",
                    requested_model="gemini",
                ),
                "document excerpt",
                [],
            )
        self.assertTrue(result.success)
        self.assertEqual(router.call_args[0][1], "gemini")

        with patch(
            "app.services.retrieval_service.build_conversation_document_context",
            return_value="retrieved context",
        ), patch.object(
            UnifiedAIRouter, "generate", return_value=router_result
        ) as router:
            result = KnowledgeAgent()._answer_from_documents(
                AgentContext(
                    user_id=1,
                    conversation_id=1,
                    message="what does the document say?",
                    requested_model="gemini",
                )
            )
        self.assertTrue(result.success)
        self.assertEqual(router.call_args[0][1], "gemini")

        with patch(
            "app.services.memory_service.get_user_memories_prompt",
            return_value="likes tea",
        ), patch.object(
            UnifiedAIRouter, "generate", return_value=router_result
        ) as router:
            result = MemoryAgent().run(
                AgentContext(
                    user_id=1,
                    message="what do you remember?",
                    requested_model="gemini",
                )
            )
        self.assertTrue(result.success)
        self.assertEqual(router.call_args[0][1], "gemini")


if __name__ == "__main__":
    unittest.main()
