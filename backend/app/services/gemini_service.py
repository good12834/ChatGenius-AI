import logging
import threading
import time

from flask import current_app
from google import genai

logger = logging.getLogger(__name__)

DEFAULT_MODEL = "gemini-3.8-flash"
MAX_CACHE_ENTRIES = 256

# Identical prompts are cached in-process to save free-tier quota. Keys are
# (kind, prompt) so a plain answer can never be served for a grounded request.
_cache = {}
_cache_lock = threading.Lock()


class GeminiProviderError(RuntimeError):
    """The Gemini API could not generate a response."""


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

        timeout_ms = current_app.config.get("GEMINI_TIMEOUT_MS", 15000)

        try:
            client = create_client(api_key, timeout_ms)
        except Exception as error:
            logger.warning(
                "Gemini client initialization failed (%s)",
                type(error).__name__,
            )
            raise GeminiProviderError(
                "Gemini is temporarily unavailable."
            ) from None

        last_error = None
        for model in model_chain():
            try:
                response = client.models.generate_content(
                    model=model,
                    contents=prompt,
                )
            except Exception as error:
                # A rate-limited or retired model should not fail the whole
                # request while other models in the chain are still usable.
                last_error = error
                logger.warning(
                    "Gemini model %s failed (%s); trying next model",
                    model,
                    type(error).__name__,
                )
                continue

            answer = (getattr(response, "text", None) or "").strip()
            if not answer:
                logger.warning(
                    "Gemini model %s returned an empty response; "
                    "trying next model",
                    model,
                )
                continue

            result = {
                "success": True,
                "provider": "gemini",
                "model": model,
                "answer": answer,
            }
            cache_set("plain", prompt, result)
            return {**result, "cached": False}

        # Never expose provider error details to the frontend or logs.
        logger.warning(
            "Gemini generation failed on every model (%s)",
            type(last_error).__name__ if last_error else "UnknownError",
        )
        raise GeminiProviderError(
            "Gemini is temporarily unavailable."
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

        timeout_ms = current_app.config.get("GEMINI_TIMEOUT_MS", 15000)
        try:
            client = create_client(api_key, timeout_ms)
        except Exception as error:
            logger.warning(
                "Gemini client initialization failed (%s)",
                type(error).__name__,
            )
            raise GeminiProviderError(
                "Gemini is temporarily unavailable."
            ) from None

        last_error = None
        for model in model_chain():
            emitted = []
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
                    raise GeminiProviderError(
                        "Gemini stream was interrupted."
                    ) from None
                last_error = error
                logger.warning(
                    "Gemini stream model %s failed (%s); trying next model",
                    model,
                    type(error).__name__,
                )
                continue

            answer = "".join(emitted).strip()
            if answer:
                cache_set("plain", prompt, {
                    "success": True,
                    "provider": "gemini",
                    "model": model,
                    "answer": answer,
                })
                return

        logger.warning(
            "Gemini streaming failed on every model (%s)",
            type(last_error).__name__ if last_error else "UnknownError",
        )
        raise GeminiProviderError(
            "Gemini is temporarily unavailable."
        ) from None
