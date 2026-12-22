import logging

from flask import current_app
from google.genai import types

from app.services.gemini_service import (
    GeminiProviderError,
    cache_get,
    cache_set,
    create_client,
    model_chain,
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

        timeout_ms = current_app.config.get("GEMINI_TIMEOUT_MS", 120000)

        cached = cache_get("search", prompt)
        if cached is not None:
            return {**cached, "cached": True}

        try:
            client = create_client(api_key, timeout_ms)
        except Exception as error:
            logger.warning(
                "Gemini search client initialization failed (%s)",
                type(error).__name__,
            )
            raise GeminiProviderError(
                "Gemini search is temporarily unavailable."
            ) from None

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

        last_error = None
        for candidate_model in model_chain():
            try:
                response = client.models.generate_content(
                    model=candidate_model,
                    contents=prompt,
                    config=config,
                )
            except Exception as error:
                last_error = error
                logger.warning(
                    "Grounded model %s failed (%s); trying next model",
                    candidate_model,
                    type(error).__name__,
                )
                continue

            answer = (getattr(response, "text", None) or "").strip()
            if not answer:
                logger.warning(
                    "Grounded model %s returned an empty response; "
                    "trying next model",
                    candidate_model,
                )
                continue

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

        logger.warning(
            "Gemini grounded search failed on every model (%s)",
            type(last_error).__name__ if last_error else "UnknownError",
        )
        raise GeminiProviderError(
            "Gemini search is temporarily unavailable."
        ) from None
