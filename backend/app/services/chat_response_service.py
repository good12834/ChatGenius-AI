import json
import logging
import os
import time
from dataclasses import replace

import requests
from flask import current_app, has_app_context

from app.services.gemini_service import GeminiProviderError, create_client
from app.services.provider_resilience import (
    CATEGORY_EMPTY_RESPONSE,
    CATEGORY_STREAM_INTERRUPTED,
    OPERATION_CHAT,
    OPERATION_STREAM,
    PROVIDER_GEMINI,
    PROVIDER_OLLAMA,
    ProviderCallError,
    classify_http_failure,
    classify_provider_failure,
    get_registry,
    get_timeout_policy,
    make_failure,
    resolve_gemini_timeout_ms,
    resolve_ollama_timeout_seconds,
    retry_after_failure,
)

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

    @staticmethod
    def _history_messages(message, history):
        messages = []
        for item in history or []:
            if item.get("role") in ("user", "assistant"):
                messages.append({
                    "role": item["role"],
                    "content": item["content"],
                })
        messages.append({"role": "user", "content": message})
        return messages

    def ask_ollama(self, message, history=None):
        """Generate a response using Ollama (local AI)."""
        messages = self._history_messages(message, history)
        registry = get_registry()
        retries_used = 0
        timeout = resolve_ollama_timeout_seconds(OPERATION_CHAT)

        while True:
            denied = registry.before_call(PROVIDER_OLLAMA, OPERATION_CHAT)
            if denied is not None:
                logger.warning(
                    "Ollama chat blocked by circuit breaker (category=%s)",
                    denied.category,
                )
                return ""

            started = time.monotonic()
            try:
                response = requests.post(
                    f"{self.ollama_url}/api/chat",
                    json={
                        "model": self.ollama_model,
                        "messages": messages,
                        "stream": False,
                        "options": self._ollama_options(),
                    },
                    timeout=timeout,
                )
                if response.status_code != 200:
                    info = classify_http_failure(
                        PROVIDER_OLLAMA,
                        response.status_code,
                        body=getattr(response, "text", "") or "",
                        headers=getattr(response, "headers", None),
                        operation=OPERATION_CHAT,
                    )
                    registry.record_failure(
                        PROVIDER_OLLAMA,
                        info,
                        latency_ms=(time.monotonic() - started) * 1000,
                    )
                    logger.warning(
                        "Ollama chat request failed with status %s "
                        "(category=%s)",
                        response.status_code,
                        info.category,
                    )
                    if retry_after_failure(
                        PROVIDER_OLLAMA, info, retries_used
                    ):
                        retries_used += 1
                        continue
                    return ""
                data = response.json()
                payload = data.get("message") or {}
                if not isinstance(payload, dict):
                    return ""
                content = payload.get("content", "") or ""
                if not content.strip():
                    info = make_failure(
                        PROVIDER_OLLAMA,
                        CATEGORY_EMPTY_RESPONSE,
                        OPERATION_CHAT,
                    )
                    registry.record_failure(PROVIDER_OLLAMA, info)
                    logger.warning(
                        "Ollama chat returned an empty response "
                        "(category=%s)",
                        info.category,
                    )
                    return ""
                registry.record_success(
                    PROVIDER_OLLAMA,
                    latency_ms=(time.monotonic() - started) * 1000,
                    operation=OPERATION_CHAT,
                )
                return content
            except Exception as error:
                info = classify_provider_failure(
                    PROVIDER_OLLAMA,
                    error,
                    operation=OPERATION_CHAT,
                )
                registry.record_failure(
                    PROVIDER_OLLAMA,
                    info,
                    latency_ms=(time.monotonic() - started) * 1000,
                )
                logger.warning(
                    "Ollama chat request failed (%s, category=%s)",
                    type(error).__name__,
                    info.category,
                )
                if retry_after_failure(PROVIDER_OLLAMA, info, retries_used):
                    retries_used += 1
                    continue
                return ""

    def ask_gemini(self, message, history=None):
        """Generate a response using Gemini (cloud AI)."""
        if not self.gemini_api_key:
            return ""

        gemini_messages = []
        for item in history or []:
            if item.get("role") in ("user", "assistant"):
                gemini_messages.append({
                    "role": item["role"],
                    "parts": [{"text": item["content"]}],
                })
        gemini_messages.append({
            "role": "user",
            "parts": [{"text": message}],
        })

        registry = get_registry()
        retries_used = 0
        timeout_ms = resolve_gemini_timeout_ms(OPERATION_CHAT)

        while True:
            denied = registry.before_call(PROVIDER_GEMINI, OPERATION_CHAT)
            if denied is not None:
                logger.warning(
                    "Gemini request blocked by circuit breaker "
                    "(category=%s)",
                    denied.category,
                )
                return ""

            started = time.monotonic()
            try:
                client = create_client(
                    self.gemini_api_key, timeout_ms
                )
                response = client.models.generate_content(
                    model=self.gemini_model,
                    contents=gemini_messages,
                )
                content = response.text or ""
                if not content.strip():
                    info = make_failure(
                        PROVIDER_GEMINI,
                        CATEGORY_EMPTY_RESPONSE,
                        OPERATION_CHAT,
                    )
                    registry.record_failure(PROVIDER_GEMINI, info)
                    logger.warning(
                        "Gemini request returned an empty response "
                        "(category=%s)",
                        info.category,
                    )
                    return ""
                registry.record_success(
                    PROVIDER_GEMINI,
                    latency_ms=(time.monotonic() - started) * 1000,
                    operation=OPERATION_CHAT,
                )
                return content
            except Exception as error:
                info = classify_provider_failure(
                    PROVIDER_GEMINI,
                    error,
                    operation=OPERATION_CHAT,
                )
                registry.record_failure(
                    PROVIDER_GEMINI,
                    info,
                    latency_ms=(time.monotonic() - started) * 1000,
                )
                logger.warning(
                    "Gemini request failed (%s, category=%s)",
                    type(error).__name__,
                    info.category,
                )
                if retry_after_failure(
                    PROVIDER_GEMINI, info, retries_used
                ):
                    retries_used += 1
                    continue
                return ""

    def stream_ollama(self, message, history=None):
        """Stream text chunks from Ollama (local AI)."""
        messages = self._history_messages(message, history)
        registry = get_registry()
        retries_used = 0
        timeout_policy = get_timeout_policy(
            PROVIDER_OLLAMA, OPERATION_STREAM
        )
        timeout = (
            timeout_policy.connect_timeout_seconds,
            timeout_policy.total_timeout_seconds,
        )

        while True:
            denied = registry.before_call(PROVIDER_OLLAMA, OPERATION_STREAM)
            if denied is not None:
                failure = replace(
                    denied,
                    public_message="Ollama is temporarily unavailable.",
                )
                logger.warning(
                    "Ollama stream blocked by circuit breaker "
                    "(category=%s)",
                    failure.category,
                )
                raise ProviderCallError(failure)

            started = time.monotonic()
            emitted = False
            response = None
            try:
                response = requests.post(
                    f"{self.ollama_url}/api/chat",
                    json={
                        "model": self.ollama_model,
                        "messages": messages,
                        "stream": True,
                        "options": self._ollama_options(),
                    },
                    stream=True,
                    timeout=timeout,
                )
                if response.status_code != 200:
                    info = classify_http_failure(
                        PROVIDER_OLLAMA,
                        response.status_code,
                        body=getattr(response, "text", "") or "",
                        headers=getattr(response, "headers", None),
                        operation=OPERATION_STREAM,
                    )
                    registry.record_failure(
                        PROVIDER_OLLAMA,
                        info,
                        latency_ms=(time.monotonic() - started) * 1000,
                    )
                    logger.warning(
                        "Ollama stream request failed with status %s "
                        "(category=%s)",
                        response.status_code,
                        info.category,
                    )
                    if retry_after_failure(
                        PROVIDER_OLLAMA, info, retries_used
                    ):
                        retries_used += 1
                        continue
                    raise ProviderCallError(info)

                response.raise_for_status()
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
                        emitted = True
                        yield content
                    if chunk.get("done"):
                        break
                registry.record_success(
                    PROVIDER_OLLAMA,
                    latency_ms=(time.monotonic() - started) * 1000,
                    operation=OPERATION_STREAM,
                )
                return
            except ProviderCallError:
                raise
            except Exception as error:
                info = classify_provider_failure(
                    PROVIDER_OLLAMA,
                    error,
                    operation=OPERATION_STREAM,
                    partial=emitted,
                )
                if emitted:
                    info = replace(
                        info,
                        category=CATEGORY_STREAM_INTERRUPTED,
                        public_message="Ollama stream was interrupted.",
                        retryable=False,
                        model_failover=False,
                        fallback_eligible=False,
                        partial=True,
                    )
                registry.record_failure(
                    PROVIDER_OLLAMA,
                    info,
                    latency_ms=(time.monotonic() - started) * 1000,
                )
                logger.warning(
                    "Ollama stream request failed (%s, category=%s)",
                    type(error).__name__,
                    info.category,
                )
                if not emitted and retry_after_failure(
                    PROVIDER_OLLAMA, info, retries_used
                ):
                    retries_used += 1
                    continue
                raise ProviderCallError(info) from None
            finally:
                if response is not None:
                    try:
                        response.close()
                    except Exception:
                        pass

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

        registry = get_registry()
        retries_used = 0
        timeout_ms = resolve_gemini_timeout_ms(OPERATION_CHAT)

        while True:
            denied = registry.before_call(PROVIDER_GEMINI, OPERATION_STREAM)
            if denied is not None:
                failure = replace(
                    denied,
                    public_message="Gemini is temporarily unavailable.",
                )
                logger.warning(
                    "Gemini stream blocked by circuit breaker "
                    "(category=%s)",
                    failure.category,
                )
                raise GeminiProviderError(
                    "Gemini is temporarily unavailable.",
                    failure=failure,
                ) from None

            started = time.monotonic()
            emitted = False
            try:
                client = create_client(
                    self.gemini_api_key, timeout_ms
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
                registry.record_success(
                    PROVIDER_GEMINI,
                    latency_ms=(time.monotonic() - started) * 1000,
                    operation=OPERATION_STREAM,
                )
                return
            except Exception as error:
                info = classify_provider_failure(
                    PROVIDER_GEMINI,
                    error,
                    operation=OPERATION_STREAM,
                    partial=emitted,
                )
                if emitted:
                    info = replace(
                        info,
                        category=CATEGORY_STREAM_INTERRUPTED,
                        public_message="Gemini stream was interrupted.",
                        retryable=False,
                        model_failover=False,
                        fallback_eligible=False,
                        partial=True,
                    )
                registry.record_failure(
                    PROVIDER_GEMINI,
                    info,
                    latency_ms=(time.monotonic() - started) * 1000,
                )
                logger.warning(
                    "Gemini stream request failed (%s, category=%s)",
                    type(error).__name__,
                    info.category,
                )
                if emitted:
                    raise GeminiProviderError(
                        "Gemini stream was interrupted.",
                        failure=info,
                    ) from None
                if retry_after_failure(
                    PROVIDER_GEMINI, info, retries_used
                ):
                    retries_used += 1
                    continue
                failure = replace(
                    info,
                    public_message="Gemini is temporarily unavailable.",
                )
                raise GeminiProviderError(
                    "Gemini is temporarily unavailable.",
                    failure=failure,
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
