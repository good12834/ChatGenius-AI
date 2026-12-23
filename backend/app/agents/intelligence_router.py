import logging

from flask import current_app

from app.agents.query_classifier import QueryClassifier
from app.services.ollama_service import OllamaService
from app.services.gemini_service import GeminiService
from app.services.gemini_search_service import GeminiSearchService
from app.services.news_fallback_service import NewsFallbackService
from app.services.provider_resilience import (
    OPERATION_CHAT,
    PROVIDER_GEMINI,
    PROVIDER_OLLAMA,
    ProviderCallError,
    ProviderFailureInfo,
    classify_provider_failure,
    fallback_allowed as can_fallback,
    get_registry,
)
from app.services.research_service import ResearchService
from app.services.weather_fallback_service import WeatherFallbackService
from app.services.web_fallback_service import WebFallbackService

SUPPORTED_MODES = ("auto", "local", "cloud", "web", "research")

logger = logging.getLogger(__name__)


class IntelligenceRouter:
    @staticmethod
    def generate(prompt, mode="auto", context=None, allow_fallback=None):
        if mode not in SUPPORTED_MODES:
            raise ValueError("Invalid intelligence mode.")

        # Only automatic routing (or a caller that explicitly preserved the
        # original ``auto`` selection) may fall back from Gemini to Ollama.
        fallback_ok = (
            mode == "auto" if allow_fallback is None else bool(allow_fallback)
        )

        classification = QueryClassifier.classify(
            prompt, requested_mode=mode
        )

        # Allow the user to override automatic classification.
        if mode == "local":
            classification.update({
                "intent": "local",
                "provider": "ollama",
                "web_search": False,
                "research": False,
                "reason": "Manual local AI selection.",
            })
        elif mode == "cloud":
            classification.update({
                "intent": "cloud",
                "provider": "gemini",
                "web_search": False,
                "research": False,
                "reason": "Manual Gemini selection.",
            })

            # A current-information question still needs Google Search,
            # even when the user explicitly picks Gemini.
            automatic = QueryClassifier.classify(prompt)
            if automatic["web_search"]:
                classification.update({
                    "web_search": True,
                    "research": automatic["research"],
                    "reason": (
                        "Manual Gemini selection with Google Search for "
                        "current information."
                    ),
                })
        elif mode == "web":
            classification.update({
                "intent": "web_search",
                "provider": "gemini",
                "web_search": True,
                "research": False,
                "reason": "Manual web search selection.",
            })
        elif mode == "research":
            classification.update({
                "intent": "deep_research",
                "provider": "gemini",
                "web_search": True,
                "research": True,
                "reason": "Manual deep research selection.",
            })

        # History/context is appended for the model only. Classification and
        # tool detection always use the current question so old messages
        # cannot change routing or location/news extraction.
        request_prompt = prompt
        if context:
            request_prompt = (
                f"{context}\n\nCurrent question:\n{prompt}"
            )

        def invoke_gemini(prompt_text, state):
            try:
                return GeminiService.generate_response(prompt_text), state
            except Exception as error:
                if not fallback_ok:
                    raise
                failure = getattr(error, "failure", None)
                if not isinstance(failure, ProviderFailureInfo):
                    failure = classify_provider_failure(
                        PROVIDER_GEMINI,
                        error,
                        operation=OPERATION_CHAT,
                    )
                if not can_fallback(failure, allow_fallback=fallback_ok):
                    raise
                get_registry().record_fallback(
                    PROVIDER_GEMINI,
                    PROVIDER_OLLAMA,
                    failure.category,
                )
                logger.warning(
                    "Gemini failed (category=%s); falling back to local "
                    "Ollama for an automatic request.",
                    failure.category,
                )
                try:
                    fallback_result = OllamaService.generate_response(
                        prompt_text
                    )
                except Exception as fallback_error:
                    fallback_info = getattr(
                        fallback_error, "failure", None
                    )
                    if not isinstance(fallback_info, ProviderFailureInfo):
                        fallback_info = classify_provider_failure(
                            PROVIDER_OLLAMA,
                            fallback_error,
                            operation=OPERATION_CHAT,
                        )
                    raise ProviderCallError(fallback_info) from None
                updated_state = {
                    **state,
                    "intent": "local",
                    "provider": "ollama",
                    "reason": (
                        "Gemini was unavailable "
                        f"({failure.category}); routed to local Ollama."
                    ),
                    "fallback_used": True,
                    "fallback_from": PROVIDER_GEMINI,
                    "fallback_reason": failure.category,
                }
                return fallback_result, updated_state

        if classification["web_search"]:
            if not current_app.config.get("GEMINI_ENABLED", False):
                raise RuntimeError("Gemini is disabled.")

            try:
                if classification["research"]:
                    result = ResearchService.research(request_prompt)
                else:
                    result = GeminiSearchService.generate_response(
                        request_prompt
                    )
            except Exception as error:
                if not current_app.config.get("AI_FALLBACK_ENABLED", True):
                    raise

                logger.warning(
                    "Grounded search failed (%s); trying fallback sources",
                    type(error).__name__,
                )

                result = None

                # Google grounding is unavailable (quota/entitlement). For
                # weather questions, answer from live Open-Meteo data.
                if current_app.config.get(
                    "WEATHER_FALLBACK_ENABLED", False
                ):
                    try:
                        result = WeatherFallbackService.generate_response(
                            prompt
                        )
                        classification = {
                            **classification,
                            "reason": (
                                "Google Search was unavailable, so ChatGenius "
                                "answered using live Open-Meteo weather data."
                            ),
                            "search_failed": True,
                            "search_provider": "open-meteo",
                        }
                    except Exception as error:
                        logger.warning(
                            "Weather fallback failed (%s)",
                            type(error).__name__,
                        )
                        result = None

                if result is None and current_app.config.get(
                    "NEWS_FALLBACK_ENABLED", False
                ):
                    try:
                        result = NewsFallbackService.generate_response(prompt)
                        if classification["research"]:
                            result = ResearchService.as_research_report(
                                result, "news_headlines_fallback"
                            )
                        classification = {
                            **classification,
                            "reason": (
                                "Google Search was unavailable, so ChatGenius "
                                "answered using current Google News headlines."
                            ),
                            "search_failed": True,
                            "search_provider": "google_news",
                        }
                    except Exception as error:
                        logger.debug(
                            "News fallback not applicable (%s)",
                            type(error).__name__,
                        )
                        result = None

                if result is None:
                    try:
                        result = WebFallbackService.generate_response(
                            request_prompt,
                            research_mode=classification["research"],
                        )
                        if classification["research"]:
                            result = ResearchService.as_research_report(
                                result, "duckduckgo_research_fallback"
                            )
                        classification = {
                            **classification,
                            "reason": (
                                "Google Search was unavailable, so ChatGenius "
                                "answered using live DuckDuckGo web search."
                            ),
                            "search_failed": False,
                            "search_provider": "duckduckgo",
                        }
                    except Exception as error:
                        logger.warning(
                            "DuckDuckGo web fallback failed (%s)",
                            type(error).__name__,
                        )
                        result = None

                if result is None and classification["research"]:
                    # Keep the research response shape, but mark it clearly
                    # as unverified so the UI can warn the user.
                    try:
                        result = ResearchService.generate_unverified(
                            request_prompt
                        )
                        classification = {
                            **classification,
                            "reason": (
                                "Google Search was unavailable, so ChatGenius "
                                "produced an unverified research report from "
                                "the model's own knowledge."
                            ),
                            "search_failed": True,
                        }
                    except Exception as error:
                        logger.warning(
                            "Unverified research fallback failed (%s)",
                            type(error).__name__,
                        )
                        result = None

                if result is None:
                    # Last resort: plain Gemini. Only automatic routing may
                    # fall back to local Ollama if Gemini itself is down.
                    result, classification = invoke_gemini(
                        request_prompt,
                        {
                            **classification,
                            "reason": (
                                "Google Search was unavailable, so Gemini "
                                "answered without live search."
                            ),
                            "search_failed": True,
                        },
                    )
                    if not classification.get("fallback_used"):
                        classification = {
                            **classification,
                            "reason": (
                                "Google Search was unavailable, so Gemini "
                                "answered without live search."
                            ),
                            "search_failed": True,
                        }
                    result = {**result, "grounded": False}
        elif classification["provider"] == "gemini":
            if fallback_ok and not current_app.config.get(
                "GEMINI_ENABLED", False
            ):
                result = OllamaService.generate_response(request_prompt)
                classification = {
                    **classification,
                    "intent": "local",
                    "provider": "ollama",
                    "reason": "Gemini is disabled; routed to local Ollama.",
                    "fallback_used": True,
                    "fallback_from": PROVIDER_GEMINI,
                    "fallback_reason": "disabled",
                }
            else:
                result, classification = invoke_gemini(
                    request_prompt, classification
                )
        else:
            result = OllamaService.generate_response(request_prompt)

        return {
            **result,
            "mode": mode,
            "grounded": bool(result.get("grounded", False)),
            "sources": result.get("sources", []),
            "classification": classification,
        }
