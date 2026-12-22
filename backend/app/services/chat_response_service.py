import json
import logging
import os

import requests
from flask import current_app, has_app_context

from app.services.gemini_service import GeminiProviderError, create_client

logger = logging.getLogger(__name__)


def _setting(key, default=None):
    """Read an app config value when inside an app context, else env."""
    if has_app_context():
        value = current_app.config.get(key)
        if value is not None:
            return value
    return os.getenv(key, default)


class ChatResponseService:
    """Generate responses using the selected AI provider."""

    def __init__(self):
        self.ollama_url = str(
            _setting("OLLAMA_BASE_URL")
            or _setting("OLLAMA_HOST")
            or "http://localhost:11434"
        ).rstrip("/")
        self.ollama_model = (
            _setting("OLLAMA_DEFAULT_MODEL")
            or _setting("OLLAMA_DEFAULT_CHAT_MODEL")
            or os.getenv("OLLAMA_MODEL")
            or "llama3.2"
        )
        try:
            self.ollama_context_length = int(
                _setting("OLLAMA_CONTEXT_LENGTH", "8192") or 8192
            )
        except (TypeError, ValueError):
            self.ollama_context_length = 8192
        try:
            self.ollama_timeout = int(
                _setting("AI_REQUEST_TIMEOUT", "180") or 180
            )
        except (TypeError, ValueError):
            self.ollama_timeout = 180
        self.gemini_api_key = _setting("GEMINI_API_KEY")
        self.gemini_model = _setting("GEMINI_MODEL", "gemini-3.8-flash")
        try:
            self.gemini_timeout_ms = int(
                _setting("GEMINI_TIMEOUT_MS", "120000") or 120000
            )
        except (TypeError, ValueError):
            self.gemini_timeout_ms = 120000

    def _ollama_options(self):
        return {"num_ctx": self.ollama_context_length}

    def ask_ollama(self, message, history=None):
        """Generate a response using Ollama (local AI)."""
        messages = []
        for item in history or []:
            if item.get("role") in ("user", "assistant"):
                messages.append({
                    "role": item["role"],
                    "content": item["content"]
                })
        messages.append({
            "role": "user",
            "content": message
        })

        try:
            response = requests.post(
                f"{self.ollama_url}/api/chat",
                json={
                    "model": self.ollama_model,
                    "messages": messages,
                    "stream": False,
                    "options": self._ollama_options(),
                },
                timeout=self.ollama_timeout,
            )
            if response.status_code != 200:
                logger.warning(
                    "Ollama chat request failed with status %s",
                    response.status_code,
                )
                return ""
            data = response.json()
            message = data.get("message") or {}
            if not isinstance(message, dict):
                return ""
            return message.get("content", "") or ""
        except Exception:
            logger.warning(
                "Ollama chat request failed", exc_info=True
            )
            return ""

    def ask_gemini(self, message, history=None):
        """Generate a response using Gemini (cloud AI)."""
        if not self.gemini_api_key:
            return ""

        try:
            client = create_client(
                self.gemini_api_key, self.gemini_timeout_ms
            )

            gemini_messages = []
            for item in history or []:
                if item.get("role") in ("user", "assistant"):
                    gemini_messages.append({
                        "role": item["role"],
                        "parts": [{"text": item["content"]}]
                    })
            gemini_messages.append({
                "role": "user",
                "parts": [{"text": message}]
            })

            response = client.models.generate_content(
                model=self.gemini_model,
                contents=gemini_messages
            )
            return response.text or ""
        except Exception as error:
            logger.warning(
                "Gemini request failed (%s)", type(error).__name__
            )
            return ""

    def stream_ollama(self, message, history=None):
        """Stream text chunks from Ollama (local AI)."""
        messages = []
        for item in history or []:
            if item.get("role") in ("user", "assistant"):
                messages.append({
                    "role": item["role"],
                    "content": item["content"],
                })
        messages.append({
            "role": "user",
            "content": message,
        })

        response = requests.post(
            f"{self.ollama_url}/api/chat",
            json={
                "model": self.ollama_model,
                "messages": messages,
                "stream": True,
                "options": self._ollama_options(),
            },
            stream=True,
            timeout=(10, max(300, self.ollama_timeout)),
        )
        response.raise_for_status()
        try:
            for line in response.iter_lines():
                if not line:
                    continue
                try:
                    data = line.decode("utf-8").strip()
                except UnicodeDecodeError:
                    continue
                if not data:
                    continue
                # Ollama's native API streams NDJSON (one JSON object per
                # line). Tolerate SSE-framed proxies that prefix "data:".
                if data.startswith("data:"):
                    data = data[len("data:"):].strip()
                if not data:
                    continue
                try:
                    chunk = json.loads(data)
                except ValueError:
                    continue
                message_obj = chunk.get("message") or {}
                content = (
                    message_obj.get("content")
                    if isinstance(message_obj, dict)
                    else None
                )
                if content:
                    yield content
                if chunk.get("done"):
                    break
        finally:
            response.close()

    def stream_gemini(self, message, history=None):
        """Stream text chunks from Gemini (cloud AI)."""
        if not self.gemini_api_key:
            raise RuntimeError("Gemini API key is not configured.")

        history_text = ""
        for item in history or []:
            if item.get("role") in ("user", "assistant"):
                history_text += (
                    f"\n{item['role'].upper()}: {item['content']}"
                )
        prompt = f"""You are ChatGenius AI, a helpful AI assistant.
Previous conversation:{history_text}
Current question:{message}
Answer clearly and accurately."""

        emitted = False
        try:
            client = create_client(
                self.gemini_api_key, self.gemini_timeout_ms
            )
            stream = client.models.generate_content_stream(
                model=self.gemini_model,
                contents=prompt,
            )
            for chunk in stream:
                text = getattr(chunk, "text", None)
                if text:
                    emitted = True
                    yield text
        except Exception as error:
            logger.warning(
                "Gemini stream request failed (%s)", type(error).__name__
            )
            if emitted:
                raise GeminiProviderError(
                    "Gemini stream was interrupted."
                ) from None
            raise GeminiProviderError(
                "Gemini is temporarily unavailable."
            ) from None

    def stream_generate(self, message, provider="auto", history=None):
        """Return (selected_provider, generator) for streaming.

        For this first streaming implementation, ``auto`` selects Ollama.
        It does not silently switch to Gemini if Ollama fails, because
        switching providers after sending part of an answer could produce
        duplicate or contradictory text.
        """
        if provider in ("auto", "local"):
            selected_provider = "ollama"
            generator = self.stream_ollama(message, history)
        elif provider == "cloud":
            selected_provider = "gemini"
            generator = self.stream_gemini(message, history)
        else:
            raise ValueError("Unsupported provider.")
        return selected_provider, generator

    def generate(self, message, provider="auto", history=None):
        """
        Generate a response using the selected provider.

        Privacy behavior:
        - provider="local": always stays local (Ollama only)
        - provider="cloud": always uses Gemini
        - provider="auto": tries local first, falls back to cloud if configured
        """
        if provider == "local":
            answer = self.ask_ollama(message, history)
            selected_provider = "ollama"
            return answer, selected_provider

        if provider == "cloud":
            answer = self.ask_gemini(message, history)
            selected_provider = "gemini"
            return answer, selected_provider

        # provider == "auto": try local first, then cloud
        answer = self.ask_ollama(message, history)
        selected_provider = "ollama"

        if not answer.strip() and self.gemini_api_key:
            answer = self.ask_gemini(message, history)
            selected_provider = "gemini"

        return answer, selected_provider