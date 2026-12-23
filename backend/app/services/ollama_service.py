import logging
import os
import time
from dataclasses import replace

import httpx
from flask import current_app, has_app_context
from ollama import Client, ResponseError

from app.services.provider_resilience import (
    CATEGORY_CONNECTION,
    CATEGORY_EMPTY_RESPONSE,
    CATEGORY_UNAVAILABLE_MODEL,
    OPERATION_CHAT,
    OPERATION_STREAM,
    PROVIDER_OLLAMA,
    ProviderCallError,
    ProviderFailureInfo,
    classify_provider_failure,
    get_registry,
    get_retry_policy,
    make_failure,
    resolve_ollama_timeout_seconds,
    retry_after_failure,
)

logger = logging.getLogger(__name__)

OLLAMA_HOST = os.getenv(
    "OLLAMA_HOST",
    "http://localhost:11434"
)

DEFAULT_MODEL = (
    os.getenv("OLLAMA_DEFAULT_MODEL")
    or os.getenv("OLLAMA_DEFAULT_CHAT_MODEL", "llama3.2")
)

TIMEOUT = int(os.getenv("OLLAMA_TIMEOUT", "120"))

# Ollama defaults to the model's full training context, which can require a
# very large KV-cache allocation (multiple GB) and fail with out-of-memory
# on typical machines. A bounded context keeps chat requests reliable.
DEFAULT_CONTEXT_LENGTH = int(
    os.getenv("OLLAMA_CONTEXT_LENGTH", "8192")
)

client = Client(
    host=OLLAMA_HOST,
    timeout=TIMEOUT
)


def _build_options(temperature, context_length=None):
    return {
        "temperature": temperature,
        "num_ctx": context_length or DEFAULT_CONTEXT_LENGTH,
    }


def _current_base_url():
    if has_app_context():
        return str(
            current_app.config.get("OLLAMA_HOST")
            or current_app.config.get("OLLAMA_BASE_URL")
            or OLLAMA_HOST
        ).rstrip("/")
    return OLLAMA_HOST


def _ollama_failure(
    error,
    *,
    operation=OPERATION_CHAT,
    partial=False,
    base_url=None,
):
    """Classify an Ollama error and apply the legacy sanitized wording."""
    info = classify_provider_failure(
        PROVIDER_OLLAMA,
        error,
        operation=operation,
        partial=partial,
    )
    if partial:
        return replace(
            info,
            category="stream_interrupted",
            public_message="Ollama stream was interrupted.",
        )

    if isinstance(error, ResponseError):
        return replace(
            info,
            category=info.category
            if info.category
            in (
                CATEGORY_UNAVAILABLE_MODEL,
                "auth",
                "configuration",
                "invalid_request",
                "server_error",
                "rate_limit",
                "quota_exhausted",
            )
            else CATEGORY_UNAVAILABLE_MODEL,
            public_message=(
                "Ollama could not complete the request. Check that the "
                "selected model is installed."
            ),
        )

    if isinstance(error, (httpx.ConnectError, httpx.ConnectTimeout)):
        url = base_url or _current_base_url()
        return replace(
            info,
            category=CATEGORY_CONNECTION,
            public_message=(
                f"Could not connect to Ollama at {url}. "
                "Make sure Ollama is running."
            ),
        )

    if isinstance(error, httpx.TimeoutException):
        return replace(
            info,
            public_message=(
                "Ollama request timed out. The local model is still "
                "thinking; try a shorter question, pick a smaller model, "
                "or increase AI_REQUEST_TIMEOUT."
            ),
        )

    if isinstance(error, httpx.RequestError):
        if info.category == CATEGORY_CONNECTION:
            url = base_url or _current_base_url()
            return replace(
                info,
                public_message=(
                    f"Could not connect to Ollama at {url}. "
                    "Make sure Ollama is running."
                ),
            )
        return replace(
            info,
            public_message="Ollama request failed. Make sure Ollama is running.",
        )

    return info


def _raise_ollama_failure(info, error=None):
    raise ProviderCallError(info) from None


def check_ollama_connection():
    """Check whether the Ollama server is reachable."""
    try:
        return {
            "connected": True,
            "models": client.list()
        }
    except Exception:
        # Never expose raw connection/provider details.
        return {
            "connected": False,
            "error": "Ollama connection failed."
        }


def get_available_models():
    """Return installed Ollama models."""
    response = client.list()

    return [
        {
            "name": model.model,
            "size": model.size
        }
        for model in response.models
    ]


def generate_response(
    messages,
    model=DEFAULT_MODEL,
    temperature=0.7,
    context_length=None
):
    """Generate a complete AI response."""
    registry = get_registry()
    retries_used = 0
    while True:
        denied = registry.before_call(PROVIDER_OLLAMA, OPERATION_CHAT)
        if denied is not None:
            raise ProviderCallError(
                replace(
                    denied,
                    public_message="Ollama is temporarily unavailable.",
                )
            )

        started = time.monotonic()
        try:
            response = client.chat(
                model=model,
                messages=messages,
                options=_build_options(temperature, context_length),
                stream=False
            )
        except Exception as error:
            info = _ollama_failure(
                error,
                operation=OPERATION_CHAT,
                base_url=_current_base_url(),
            )
            registry.record_failure(
                PROVIDER_OLLAMA,
                info,
                latency_ms=(time.monotonic() - started) * 1000,
            )
            if retry_after_failure(
                PROVIDER_OLLAMA, info, retries_used
            ):
                retries_used += 1
                continue
            _raise_ollama_failure(info)

        registry.record_success(
            PROVIDER_OLLAMA,
            latency_ms=(time.monotonic() - started) * 1000,
            operation=OPERATION_CHAT,
        )

        message = getattr(response, "message", None)
        content = (
            message.get("content")
            if isinstance(message, dict)
            else getattr(message, "content", None)
        )
        return {
            "content": content or "",
            "model": getattr(response, "model", model) or model,
            "prompt_tokens": getattr(response, "prompt_eval_count", 0) or 0,
            "completion_tokens": getattr(response, "eval_count", 0) or 0
        }


def _chunk_content(chunk):
    """Extract text from an Ollama stream chunk across client versions."""
    if isinstance(chunk, dict):
        message = chunk.get("message") or {}
        return message.get("content") if isinstance(message, dict) else None

    message = getattr(chunk, "message", None)
    if message is None:
        return None

    if isinstance(message, dict):
        return message.get("content")

    return getattr(message, "content", None)


def _stream_client_for_current_config():
    """Use app-configured host/timeout for streams, else the module client."""
    if has_app_context():
        timeout = resolve_ollama_timeout_seconds(OPERATION_STREAM)
        base_url = _current_base_url()
        if base_url != OLLAMA_HOST or timeout != TIMEOUT:
            return Client(host=base_url, timeout=timeout)
    return client


def stream_response(
    messages,
    model=DEFAULT_MODEL,
    temperature=0.7,
    context_length=None
):
    """Yield plain text tokens from a streaming Ollama chat response."""
    registry = get_registry()
    retries_used = 0
    while True:
        denied = registry.before_call(PROVIDER_OLLAMA, OPERATION_STREAM)
        if denied is not None:
            raise ProviderCallError(
                replace(
                    denied,
                    public_message="Ollama is temporarily unavailable.",
                )
            )

        started = time.monotonic()
        emitted = False
        stream = None
        stream_client = _stream_client_for_current_config()
        try:
            stream = stream_client.chat(
                model=model,
                messages=messages,
                options=_build_options(temperature, context_length),
                stream=True
            )
            for chunk in stream:
                content = _chunk_content(chunk)
                if content:
                    emitted = True
                    yield content
        except Exception as error:
            info = _ollama_failure(
                error,
                operation=OPERATION_STREAM,
                partial=emitted,
                base_url=_current_base_url(),
            )
            registry.record_failure(
                PROVIDER_OLLAMA,
                info,
                latency_ms=(time.monotonic() - started) * 1000,
            )
            if not emitted and retry_after_failure(
                PROVIDER_OLLAMA, info, retries_used
            ):
                retries_used += 1
                continue
            raise ProviderCallError(info) from None
        else:
            registry.record_success(
                PROVIDER_OLLAMA,
                latency_ms=(time.monotonic() - started) * 1000,
                operation=OPERATION_STREAM,
            )
            return
        finally:
            if stream is not None and hasattr(stream, "close"):
                try:
                    stream.close()
                except Exception:
                    pass


class OllamaService:
    @staticmethod
    def generate_response(prompt):
        """Generate a complete response using the local Ollama model."""
        if not current_app.config.get("OLLAMA_ENABLED", True):
            raise RuntimeError("Ollama integration is disabled.")

        base_url = current_app.config.get("OLLAMA_HOST", OLLAMA_HOST)
        host = (
            current_app.config.get("OLLAMA_BASE_URL")
            or base_url
        ).rstrip("/")
        model = current_app.config.get(
            "OLLAMA_DEFAULT_MODEL",
            DEFAULT_MODEL
        )
        timeout = resolve_ollama_timeout_seconds(OPERATION_CHAT)

        registry = get_registry()
        denied = registry.before_call(PROVIDER_OLLAMA, OPERATION_CHAT)
        if denied is not None:
            raise ProviderCallError(
                replace(
                    denied,
                    public_message="Ollama is temporarily unavailable.",
                )
            )

        started = time.monotonic()
        try:
            local_client = Client(host=host, timeout=timeout)
        except Exception as error:
            info = _ollama_failure(
                error,
                operation=OPERATION_CHAT,
                base_url=host,
            )
            registry.record_failure(PROVIDER_OLLAMA, info)
            raise ProviderCallError(info) from None

        retries_used = 0
        while True:
            if retries_used:
                denied = registry.before_call(
                    PROVIDER_OLLAMA, OPERATION_CHAT
                )
                if denied is not None:
                    raise ProviderCallError(
                        replace(
                            denied,
                            public_message="Ollama is temporarily unavailable.",
                        )
                    )
            attempt_started = time.monotonic()
            try:
                response = local_client.chat(
                    model=model,
                    messages=[
                        {"role": "user", "content": prompt}
                    ],
                    options=_build_options(0.7),
                    stream=False
                )
            except Exception as error:
                info = _ollama_failure(
                    error,
                    operation=OPERATION_CHAT,
                    base_url=host,
                )
                registry.record_failure(
                    PROVIDER_OLLAMA,
                    info,
                    latency_ms=(time.monotonic() - attempt_started) * 1000,
                )
                if retry_after_failure(
                    PROVIDER_OLLAMA, info, retries_used
                ):
                    retries_used += 1
                    continue
                raise ProviderCallError(info) from None

            registry.record_success(
                PROVIDER_OLLAMA,
                latency_ms=(time.monotonic() - attempt_started) * 1000,
                operation=OPERATION_CHAT,
            )
            break

        answer = (
            getattr(getattr(response, "message", None), "content", None)
            or ""
        ).strip()

        if not answer:
            info = make_failure(
                PROVIDER_OLLAMA,
                CATEGORY_EMPTY_RESPONSE,
                OPERATION_CHAT,
                public_message="Ollama returned an empty response.",
            )
            registry.record_failure(PROVIDER_OLLAMA, info)
            raise ProviderCallError(info)

        return {
            "success": True,
            "provider": "ollama",
            "model": model,
            "answer": answer,
        }
