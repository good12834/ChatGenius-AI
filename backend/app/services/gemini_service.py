import logging
import threading
import time
from dataclasses import replace

from flask import current_app
from google import genai

from app.services.provider_resilience import (
    CATEGORY_EMPTY_RESPONSE,
    OPERATION_CHAT,
    OPERATION_STREAM,
    PROVIDER_GEMINI,
    classify_provider_failure,
    get_registry,
    get_retry_policy,
    make_failure,
    resolve_gemini_timeout_ms,
    retry_after_failure,
)

logger = logging.getLogger(__name__)

DEFAULT_MODEL = "gemini-3.8-flash"
MAX_CACHE_ENTRIES = 256

# Identical prompts are cached in-process to save free-tier quota. Keys are
# (kind, prompt) so a plain answer can never be served for a grounded request.
_cache = {}
_cache_lock = threading.Lock()


class GeminiProviderError(RuntimeError):
    """The Gemini API could not generate a response."""

    def __init__(self, message, failure=None):
        self.failure = failure
        super().__init__(message)


def _gemini_error(message, failure=None):
    if failure is not None:
        failure = replace(failure, public_message=message)
    return GeminiProviderError(message, failure=failure)


def cache_get(kind, prompt):
    """Return a cached answer, or None when missing/expired/disabled."""
    ttl_ms = int(current_app.config.get("GEMINI_CACHE_TTL_MS", 0) or 0)
    if ttl_ms <= 0:
        return None

    key = (kind, prompt)
    now = time.monotonic()

    with _cache_lock:
        entry = _cache.get(key)
        if entry is None:
            return None

        stored_at, value = entry
        if (now - stored_at) * 1000 > ttl_ms:
            _cache.pop(key, None)
            return None

        return dict(value)


def create_resilient_client(
    api_key,
    timeout_ms,
    *,
    operation,
    public_message,
    error_logger=None,
    client_factory=None,
):
    """Create a Gemini client with bounded retry and sanitized failures."""
    registry = get_registry()
    active_logger = error_logger or logger
    factory = client_factory or create_client
    retries_used = 0
    while True:
        started = time.monotonic()
        try:
            return factory(api_key, timeout_ms)
        except Exception as error:
            info = classify_provider_failure(
                PROVIDER_GEMINI, error, operation=operation
            )
            registry.record_failure(
                PROVIDER_GEMINI,
                info,
                latency_ms=(time.monotonic() - started) * 1000,
            )
            active_logger.warning(
                "Gemini client initialization failed (%s, category=%s)",
                type(error).__name__,
                info.category,
            )
            if retry_after_failure(PROVIDER_GEMINI, info, retries_used):
                retries_used += 1
                denied = registry.before_call(PROVIDER_GEMINI, operation)
                if denied is not None:
                    active_logger.warning(
                        "Gemini client initialization blocked by circuit "
                        "breaker (category=%s)",
                        denied.category,
                    )
                    denied = replace(denied, public_message=public_message)
                    raise GeminiProviderError(
                        public_message, failure=denied
                    ) from None
                continue
            failure = replace(info, public_message=public_message)
            raise GeminiProviderError(public_message, failure=failure) from None


def cache_set(kind, prompt, value):
    """Store an answer when caching is enabled."""
    ttl_ms = int(current_app.config.get("GEMINI_CACHE_TTL_MS", 0) or 0)
    if ttl_ms <= 0:
        return

    key = (kind, prompt)
    now = time.monotonic()

    with _cache_lock:
        _cache[key] = (now, dict(value))

        if len(_cache) > MAX_CACHE_ENTRIES:
            oldest = sorted(_cache.items(), key=lambda item: item[1][0])
            for stale_key, _ in oldest[: len(_cache) - MAX_CACHE_ENTRIES]:
                _cache.pop(stale_key, None)


def create_client(api_key, timeout_ms):
    """Build the Gemini client used by every service.

    `enterprise=True` selects Google's Enterprise/Interactions endpoint, but
    that endpoint requires the Agent Platform API to be enabled on the Google
    Cloud project (otherwise every call fails with 403). It is therefore
    opt-in via GEMINI_ENTERPRISE_MODE so the default API-key flow keeps
    working.
    """
    options = {
        "api_key": api_key,
        # The service layer owns bounded model failover. Disable the SDK's
        # hidden multi-attempt retries so one unavailable/rate-limited model
        # cannot consume the whole request timeout before failover runs.
        "http_options": {
            "timeout": timeout_ms,
            "retry_options": {"attempts": 1},
        },
    }
    if current_app.config.get("GEMINI_ENTERPRISE_MODE", False):
        options["enterprise"] = True
    return genai.Client(**options)


def model_chain():
    """Primary model followed by the configured fallback models."""
    primary = current_app.config.get("GEMINI_MODEL") or DEFAULT_MODEL
    fallbacks = current_app.config.get("GEMINI_FALLBACK_MODELS") or []

    if isinstance(fallbacks, str):
        fallbacks = fallbacks.split(",")

    chain = []
    for model in [primary, *fallbacks]:
        name = (model or "").strip()
        if name and name not in chain:
            chain.append(name)

    return chain


class GeminiService:
    @staticmethod
    def generate_response(prompt):
        """Generate a response using Gemini Flash, with model failover."""
        if not current_app.config.get("GEMINI_ENABLED"):
            raise RuntimeError("Gemini integration is disabled.")

        cached = cache_get("plain", prompt)
        if cached is not None:
            return {**cached, "cached": True}

        api_key = current_app.config.get("GEMINI_API_KEY")
        if not api_key:
            raise RuntimeError("Gemini API key is not configured.")

        timeout_ms = resolve_gemini_timeout_ms(OPERATION_CHAT)
        registry = get_registry()
        denied = registry.before_call(PROVIDER_GEMINI, OPERATION_CHAT)
        if denied is not None:
            failure = replace(
                denied,
                public_message="Gemini is temporarily unavailable.",
            )
            logger.warning(
                "Gemini generation blocked by circuit breaker "
                "(category=%s)",
                failure.category,
            )
            raise _gemini_error(
                "Gemini is temporarily unavailable.", failure
            ) from None

        client = create_resilient_client(
            api_key,
            timeout_ms,
            operation=OPERATION_CHAT,
            public_message="Gemini is temporarily unavailable.",
        )

        retries_used = 0
        first_call_allowed = True
        last_failure = None
        stop_chain = False

        for model in model_chain():
            while True:
                if first_call_allowed:
                    first_call_allowed = False
                else:
                    denied = registry.before_call(
                        PROVIDER_GEMINI, OPERATION_CHAT
                    )
                    if denied is not None:
                        last_failure = denied
                        stop_chain = True
                        break

                started = time.monotonic()
                try:
                    response = client.models.generate_content(
                        model=model,
                        contents=prompt,
                    )
                except Exception as error:
                    info = classify_provider_failure(
                        PROVIDER_GEMINI, error, operation=OPERATION_CHAT
                    )
                    registry.record_failure(
                        PROVIDER_GEMINI,
                        info,
                        latency_ms=(time.monotonic() - started) * 1000,
                    )
                    last_failure = info
                    logger.warning(
                        "Gemini model %s failed (%s, category=%s)",
                        model,
                        type(error).__name__,
                        info.category,
                    )
                    if retry_after_failure(
                        PROVIDER_GEMINI, info, retries_used
                    ):
                        retries_used += 1
                        continue
                    if not info.model_failover:
                        stop_chain = True
                    break

                registry.record_success(
                    PROVIDER_GEMINI,
                    latency_ms=(time.monotonic() - started) * 1000,
                    operation=OPERATION_CHAT,
                )
                answer = (getattr(response, "text", None) or "").strip()
                if not answer:
                    info = make_failure(
                        PROVIDER_GEMINI,
                        CATEGORY_EMPTY_RESPONSE,
                        OPERATION_CHAT,
                    )
                    registry.record_failure(PROVIDER_GEMINI, info)
                    last_failure = info
                    logger.warning(
                        "Gemini model %s returned an empty response; "
                        "trying next model",
                        model,
                    )
                    break

                result = {
                    "success": True,
                    "provider": "gemini",
                    "model": model,
                    "answer": answer,
                }
                cache_set("plain", prompt, result)
                return {**result, "cached": False}

            if stop_chain:
                break

        # Never expose provider error details to the frontend or logs.
        logger.warning(
            "Gemini generation failed on every model (category=%s)",
            last_failure.category if last_failure else "unknown",
        )
        raise _gemini_error(
            "Gemini is temporarily unavailable.", last_failure
        ) from None

    @staticmethod
    def stream_response(prompt):
        """Stream (model, text_chunk) tuples from Gemini with model failover."""
        if not current_app.config.get("GEMINI_ENABLED"):
            raise RuntimeError("Gemini integration is disabled.")

        cached = cache_get("plain", prompt)
        if cached is not None:
            yield cached["model"], cached["answer"]
            return

        api_key = current_app.config.get("GEMINI_API_KEY")
        if not api_key:
            raise RuntimeError("Gemini API key is not configured.")

        timeout_ms = resolve_gemini_timeout_ms(OPERATION_CHAT)
        registry = get_registry()
        denied = registry.before_call(PROVIDER_GEMINI, OPERATION_STREAM)
        if denied is not None:
            failure = replace(
                denied,
                public_message="Gemini is temporarily unavailable.",
            )
            logger.warning(
                "Gemini streaming blocked by circuit breaker "
                "(category=%s)",
                failure.category,
            )
            raise _gemini_error(
                "Gemini is temporarily unavailable.", failure
            ) from None

        client = create_resilient_client(
            api_key,
            timeout_ms,
            operation=OPERATION_STREAM,
            public_message="Gemini is temporarily unavailable.",
        )

        retries_used = 0
        first_call_allowed = True
        last_failure = None
        stop_chain = False

        for model in model_chain():
            emitted = []
            while True:
                if first_call_allowed:
                    first_call_allowed = False
                else:
                    denied = registry.before_call(
                        PROVIDER_GEMINI, OPERATION_STREAM
                    )
                    if denied is not None:
                        last_failure = denied
                        stop_chain = True
                        break

                started = time.monotonic()
                try:
                    stream = client.models.generate_content_stream(
                        model=model,
                        contents=prompt,
                    )
                    for chunk in stream:
                        text = getattr(chunk, "text", None) or ""
                        if text:
                            emitted.append(text)
                            yield model, text
                except Exception as error:
                    if emitted:
                        info = classify_provider_failure(
                            PROVIDER_GEMINI,
                            error,
                            operation=OPERATION_STREAM,
                            partial=True,
                        )
                        registry.record_failure(
                            PROVIDER_GEMINI,
                            info,
                            latency_ms=(time.monotonic() - started) * 1000,
                        )
                        logger.warning(
                            "Gemini stream model %s failed (%s, "
                            "category=%s)",
                            model,
                            type(error).__name__,
                            info.category,
                        )
                        raise _gemini_error(
                            "Gemini stream was interrupted.", info
                        ) from None

                    info = classify_provider_failure(
                        PROVIDER_GEMINI,
                        error,
                        operation=OPERATION_STREAM,
                    )
                    registry.record_failure(
                        PROVIDER_GEMINI,
                        info,
                        latency_ms=(time.monotonic() - started) * 1000,
                    )
                    last_failure = info
                    logger.warning(
                        "Gemini stream model %s failed (%s, category=%s); "
                        "trying next attempt",
                        model,
                        type(error).__name__,
                        info.category,
                    )
                    if retry_after_failure(
                        PROVIDER_GEMINI, info, retries_used
                    ):
                        retries_used += 1
                        continue
                    if not info.model_failover:
                        stop_chain = True
                    break

                answer = "".join(emitted).strip()
                if answer:
                    registry.record_success(
                        PROVIDER_GEMINI,
                        latency_ms=(time.monotonic() - started) * 1000,
                        operation=OPERATION_STREAM,
                    )
                    cache_set("plain", prompt, {
                        "success": True,
                        "provider": "gemini",
                        "model": model,
                        "answer": answer,
                    })
                    return

                info = make_failure(
                    PROVIDER_GEMINI,
                    CATEGORY_EMPTY_RESPONSE,
                    OPERATION_STREAM,
                )
                registry.record_failure(PROVIDER_GEMINI, info)
                last_failure = info
                logger.warning(
                    "Gemini stream model %s returned an empty response; "
                    "trying next model",
                    model,
                )
                break

            if stop_chain:
                break

        logger.warning(
            "Gemini streaming failed on every model (category=%s)",
            last_failure.category if last_failure else "unknown",
        )
        raise _gemini_error(
            "Gemini is temporarily unavailable.", last_failure
        ) from None
