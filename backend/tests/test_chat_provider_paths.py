import os
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import httpx
from ollama import ResponseError

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from config import Config  # noqa: E402

Config.SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
Config.JWT_SECRET_KEY = "test-jwt-secret-key-for-unit-tests"
Config.SECRET_KEY = "test-secret-key"

from app import create_app  # noqa: E402
from app.extensions import db  # noqa: E402
from app.models import Conversation, Message, User  # noqa: E402
from app.services import ollama_service  # noqa: E402
from app.services.chat_orchestrator import ChatOrchestrator  # noqa: E402
from app.services.chat_response_service import ChatResponseService  # noqa: E402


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


if __name__ == "__main__":
    unittest.main()
