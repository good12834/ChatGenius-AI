import logging
import time
from dataclasses import replace

from flask import current_app
from google.genai import types

from app.services.gemini_service import (
    GeminiProviderError,
    cache_get,
    cache_set,
    create_client,
    create_resilient_client,
    model_chain,
)
from app.services.provider_resilience import (
    CATEGORY_EMPTY_RESPONSE,
    CATEGORY_UNKNOWN,
    OPERATION_SEARCH,
    PROVIDER_GEMINI,
    classify_provider_failure,
    get_registry,
    make_failure,
    resolve_gemini_timeout_ms,
    retry_after_failure,
)

logger = logging.getLogger(__name__)

DEFAULT_MODEL = "gemini-3.8-flash"
MAX_SOURCES = 10


def _extract_sources(response):
    candidates = getattr(response, "candidates", None) or []
    if not candidates:
        return []

    metadata = getattr(candidates[0], "grounding_metadata", None)
    chunks = getattr(metadata, "grounding_chunks", None) or []

    sources = []
    seen = set()

    for chunk in chunks:
        web = getattr(chunk, "web", None)
        if not web:
            continue

        uri = getattr(web, "uri", None)
        if not uri or uri in seen:
            continue

        seen.add(uri)
        sources.append({
            "title": getattr(web, "title", None) or uri,
            "url": uri,
            "domain": getattr(web, "domain", None),
        })

        if len(sources) >= MAX_SOURCES:
            break

    return sources


def _extract_search_queries(response):
    candidates = getattr(response, "candidates", None) or []
    if not candidates:
        return []

    metadata = getattr(candidates[0], "grounding_metadata", None)
    queries = getattr(metadata, "web_search_queries", None) or []

    return [
        query.strip()
        for query in queries[:10]
        if isinstance(query, str) and query.strip()
    ]


class GeminiSearchService:
    @staticmethod
    def generate_response(prompt):
        """Generate a Gemini answer grounded in Google Search."""
        if not current_app.config.get("GEMINI_ENABLED"):
            raise RuntimeError("Gemini integration is disabled.")

        api_key = current_app.config.get("GEMINI_API_KEY")
        if not api_key:
            raise RuntimeError("Gemini API key is not configured.")

        timeout_ms = resolve_gemini_timeout_ms(OPERATION_SEARCH)
        public_message = "Gemini search is temporarily unavailable."

        cached = cache_get("search", prompt)
        if cached is not None:
            return {**cached, "cached": True}

        registry = get_registry()
        denied = registry.before_call(PROVIDER_GEMINI, OPERATION_SEARCH)
        if denied is not None:
            failure = replace(denied, public_message=public_message)
            logger.warning(
                "Gemini search blocked by circuit breaker "
                "(category=%s)",
                failure.category,
            )
            raise GeminiProviderError(
                public_message, failure=failure
            ) from None

        client = create_resilient_client(
            api_key,
            timeout_ms,
            operation=OPERATION_SEARCH,
            public_message=public_message,
            error_logger=logger,
            client_factory=create_client,
        )

        config = types.GenerateContentConfig(
            system_instruction=(
                "You are ChatGenius AI with Google Search grounding. "
                "Use Google Search whenever the question depends on "
                "current, live, recent or local information such as "
                "weather, news, prices, releases or versions. Prefer "
                "search results over memory for those facts. If the "
                "search returns nothing useful, say so instead of "
                "guessing."
            ),
            tools=[
                types.Tool(
                    google_search=types.GoogleSearch()
                )
            ]
        )

        retries_used = 0
        first_call_allowed = True
        last_failure = None
        stop_chain = False

        for candidate_model in model_chain():
            while True:
                if first_call_allowed:
                    first_call_allowed = False
                else:
                    denied = registry.before_call(
                        PROVIDER_GEMINI, OPERATION_SEARCH
                    )
                    if denied is not None:
                        last_failure = denied
                        stop_chain = True
                        break

                started = time.monotonic()
                try:
                    response = client.models.generate_content(
                        model=candidate_model,
                        contents=prompt,
                        config=config,
                    )
                except Exception as error:
                    info = classify_provider_failure(
                        PROVIDER_GEMINI,
                        error,
                        operation=OPERATION_SEARCH,
                    )
                    registry.record_failure(
                        PROVIDER_GEMINI,
                        info,
                        latency_ms=(time.monotonic() - started) * 1000,
                    )
                    last_failure = info
                    logger.warning(
                        "Grounded model %s failed (%s, category=%s); "
                        "trying next attempt",
                        candidate_model,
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
                    operation=OPERATION_SEARCH,
                )
                answer = (getattr(response, "text", None) or "").strip()
                if not answer:
                    info = make_failure(
                        PROVIDER_GEMINI,
                        CATEGORY_EMPTY_RESPONSE,
                        OPERATION_SEARCH,
                    )
                    registry.record_failure(PROVIDER_GEMINI, info)
                    last_failure = info
                    logger.warning(
                        "Grounded model %s returned an empty response; "
                        "trying next model",
                        candidate_model,
                    )
                    break

                sources = _extract_sources(response)
                search_queries = _extract_search_queries(response)

                result = {
                    "success": True,
                    "provider": "gemini",
                    "model": candidate_model,
                    "answer": answer,
                    # Only claim grounding when search metadata was actually
                    # returned; the tool being available is not proof of a search.
                    "grounded": bool(sources or search_queries),
                    "sources": sources,
                    "search_queries": search_queries,
                }
                cache_set("search", prompt, result)
                return {**result, "cached": False}

            if stop_chain:
                break

        if last_failure is None:
            last_failure = make_failure(
                PROVIDER_GEMINI,
                CATEGORY_UNKNOWN,
                OPERATION_SEARCH,
                public_message=public_message,
            )
        failure = replace(last_failure, public_message=public_message)
        logger.warning(
            "Gemini grounded search failed on every model (category=%s)",
            failure.category,
        )
        raise GeminiProviderError(public_message, failure=failure) from None
