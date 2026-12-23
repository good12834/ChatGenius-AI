"""Provider runtime used by the Agent Core.

Wraps the existing routing/LLM services behind a small interface so the
orchestrator (and tests) can:

* resolve the effective route for an ``agent`` request,
* generate a grounded/plain answer through :class:`UnifiedAIRouter`,
* run a non-streaming chat completion over a message list, and
* stream text chunks for the final answer.

Tests can inject a fake runtime with the same methods; no network or model
is required.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field, replace
from typing import Any, Dict, Iterator, List, Optional

from flask import current_app

from app.agents.ai_router import UnifiedAIRouter
from app.agents.query_classifier import QueryClassifier
from app.services import ollama_service
from app.services.gemini_service import (
    DEFAULT_MODEL as GEMINI_DEFAULT_MODEL,
    GeminiService,
)
from app.services.provider_resilience import (
    OPERATION_CHAT,
    OPERATION_STREAM,
    PROVIDER_GEMINI,
    PROVIDER_OLLAMA,
    ProviderCallError,
    ProviderFailureInfo,
    classify_provider_failure,
    fallback_allowed,
    get_registry,
    make_failure,
    CATEGORY_STREAM_INTERRUPTED,
)

logger = logging.getLogger(__name__)

_SAFE_GEMINI_MESSAGES = {
    "Gemini integration is disabled.",
    "Gemini API key is not configured.",
    "Gemini is temporarily unavailable.",
    "Gemini stream was interrupted.",
}


@dataclass
class RouteDecision:
    """Effective provider route for an agent turn."""

    mode: str = "cloud"  # auto | local | cloud | web | research
    provider: str = "gemini"  # ollama | gemini
    model_name: Optional[str] = None
    classification: Dict[str, Any] = field(default_factory=dict)
    model_override: Optional[str] = None
    allow_fallback: bool = False


class ProviderRuntime:
    """Default runtime backed by the application's AI services."""

    def resolve_route(
        self,
        message: str,
        requested_model: str = "agent",
    ) -> RouteDecision:
        selection = (requested_model or "agent").strip().lower()
        if selection in ("agent", "auto"):
            selection = "auto"

        mode_map = {"gemini": "cloud", "ollama": "local"}
        mapped_mode = mode_map.get(selection, selection)
        gemini_enabled = bool(current_app.config.get("GEMINI_ENABLED", False))

        if mapped_mode in ("auto", "local", "cloud", "web", "research"):
            classification = QueryClassifier.classify(
                message, requested_mode=mapped_mode
            )
            classification = dict(classification)

            if mapped_mode == "auto":
                if classification.get("research"):
                    effective_mode = "research"
                elif classification.get("web_search"):
                    effective_mode = "web"
                elif (
                    classification.get("provider") == "gemini"
                    and gemini_enabled
                ):
                    effective_mode = "cloud"
                else:
                    effective_mode = "local"

                if (
                    effective_mode == "local"
                    and classification.get("provider") == "gemini"
                ):
                    classification.update(
                        {
                            "intent": "local",
                            "provider": "ollama",
                            "web_search": False,
                            "research": False,
                            "reason": (
                                "Gemini is disabled; routed to local Ollama."
                            ),
                        }
                    )
            else:
                # Explicit provider/mode choices are never silently rewritten
                # to another provider. When Gemini is disabled the request
                # stays on the cloud route and fails with a sanitized error.
                effective_mode = mapped_mode

            provider = "ollama" if effective_mode == "local" else "gemini"
            classification["provider"] = provider
            model_override = None
            allow_fallback = selection == "auto"
        else:
            # A specific local Ollama model was selected.
            classification = QueryClassifier.classify(message)
            classification = {
                **classification,
                "intent": "local",
                "provider": "ollama",
                "web_search": False,
                "research": False,
                "reason": "A specific local Ollama model was selected.",
            }
            effective_mode = "local"
            provider = "ollama"
            model_override = (requested_model or "").strip()
            allow_fallback = False

        model_name = model_override or self.default_model(provider)
        return RouteDecision(
            mode=effective_mode,
            provider=provider,
            model_name=model_name,
            classification=classification,
            model_override=model_override,
            allow_fallback=allow_fallback,
        )

    @staticmethod
    def default_model(provider: str) -> str:
        if provider == "ollama":
            return (
                current_app.config.get("OLLAMA_DEFAULT_MODEL")
                or ollama_service.DEFAULT_MODEL
            )
        return current_app.config.get("GEMINI_MODEL", GEMINI_DEFAULT_MODEL)

    @staticmethod
    def _gemini_failure(
        provider: str,
        error: BaseException,
        *,
        operation: str,
        partial: bool = False,
    ) -> ProviderFailureInfo:
        failure = getattr(error, "failure", None)
        if isinstance(failure, ProviderFailureInfo):
            if partial and not failure.partial:
                failure = make_failure(
                    provider,
                    CATEGORY_STREAM_INTERRUPTED,
                    operation,
                    partial=True,
                    status_code=failure.status_code,
                )
            return replace(
                failure,
                provider=provider,
                operation=operation or failure.operation,
            )
        failure = classify_provider_failure(
            provider,
            error,
            operation=operation,
            partial=partial,
        )
        message = str(error or "")
        if message in _SAFE_GEMINI_MESSAGES:
            failure = replace(failure, public_message=message)
        return failure

    @staticmethod
    def _fallback_ollama_messages(messages):
        return {
            "messages": messages,
            "model": (
                current_app.config.get("OLLAMA_DEFAULT_MODEL")
                or ollama_service.DEFAULT_MODEL
            ),
            "temperature": 0.7,
        }

    @staticmethod
    def _raise_fallback_failure(error: BaseException) -> None:
        failure = getattr(error, "failure", None)
        if not isinstance(failure, ProviderFailureInfo):
            failure = classify_provider_failure(
                PROVIDER_OLLAMA,
                error,
                operation=OPERATION_CHAT,
            )
        raise ProviderCallError(failure) from None

    def generate_answer(
        self,
        prompt: str,
        *,
        mode: str = "cloud",
        context: Optional[str] = None,
        model_override: Optional[str] = None,
        allow_fallback: Optional[bool] = None,
    ) -> Dict[str, Any]:
        """Generate a complete answer via the intelligence router."""
        requested = model_override or mode or "auto"
        result = UnifiedAIRouter.generate(
            prompt,
            requested,
            context=context,
            allow_fallback=allow_fallback,
        )
        return result

    def generate_messages(
        self,
        messages: List[Dict[str, str]],
        *,
        provider: str,
        model: Optional[str] = None,
        allow_fallback: bool = False,
    ) -> Dict[str, Any]:
        """Non-streaming completion used to decide on model-driven tools."""
        if provider == "ollama":
            model_name = model or self.default_model("ollama")
            result = ollama_service.generate_response(
                messages=messages,
                model=model_name,
                temperature=0.7,
            )
            return {
                "content": result.get("content") or "",
                "provider": "ollama",
                "model": result.get("model") or model_name,
            }

        prompt = self._flatten_messages(messages)
        try:
            result = GeminiService.generate_response(prompt)
        except Exception as error:
            failure = self._gemini_failure(
                PROVIDER_GEMINI,
                error,
                operation=OPERATION_CHAT,
            )
            if fallback_allowed(
                failure, allow_fallback=allow_fallback
            ):
                get_registry().record_fallback(
                    PROVIDER_GEMINI,
                    PROVIDER_OLLAMA,
                    failure.category,
                )
                logger.warning(
                    "Gemini message generation failed (category=%s); "
                    "falling back to local Ollama for an automatic request.",
                    failure.category,
                )
                try:
                    fallback_result = ollama_service.generate_response(
                        **self._fallback_ollama_messages(messages)
                    )
                except Exception as fallback_error:
                    self._raise_fallback_failure(fallback_error)
                return {
                    "content": fallback_result.get("content") or "",
                    "provider": "ollama",
                    "model": (
                        fallback_result.get("model")
                        or self.default_model("ollama")
                    ),
                    "fallback_from": PROVIDER_GEMINI,
                    "fallback_reason": failure.category,
                }
            raise ProviderCallError(failure) from None

        return {
            "content": result.get("answer", ""),
            "provider": "gemini",
            "model": result.get(
                "model", model or self.default_model("gemini")
            ),
        }

    def stream_messages(
        self,
        messages: List[Dict[str, str]],
        *,
        provider: str,
        model: Optional[str] = None,
        allow_fallback: bool = False,
        state: Optional[Dict[str, Any]] = None,
    ) -> Iterator[str]:
        """Yield plain-text chunks for the final answer."""
        if provider == "ollama":
            model_name = model or self.default_model("ollama")
            yield from ollama_service.stream_response(
                messages=messages,
                model=model_name,
            )
            return

        prompt = self._flatten_messages(messages)
        emitted = False
        try:
            for _model_name, text in GeminiService.stream_response(prompt):
                if text:
                    emitted = True
                    yield text
        except Exception as error:
            failure = self._gemini_failure(
                PROVIDER_GEMINI,
                error,
                operation=OPERATION_STREAM,
                partial=emitted,
            )
            if emitted:
                failure = replace(
                    failure,
                    category=CATEGORY_STREAM_INTERRUPTED,
                    public_message="Gemini stream was interrupted.",
                    retryable=False,
                    model_failover=False,
                    fallback_eligible=False,
                    partial=True,
                )
                raise ProviderCallError(failure) from None
            if fallback_allowed(
                failure, allow_fallback=allow_fallback
            ):
                get_registry().record_fallback(
                    PROVIDER_GEMINI,
                    PROVIDER_OLLAMA,
                    failure.category,
                )
                logger.warning(
                    "Gemini stream failed before any tokens "
                    "(category=%s); falling back to local Ollama for an "
                    "automatic request.",
                    failure.category,
                )
                if state is not None:
                    state["provider"] = PROVIDER_OLLAMA
                    state["fallback_from"] = PROVIDER_GEMINI
                    state["fallback_reason"] = failure.category
                try:
                    yield from ollama_service.stream_response(
                        **self._fallback_ollama_messages(messages)
                    )
                except Exception as fallback_error:
                    self._raise_fallback_failure(fallback_error)
                return
            raise ProviderCallError(failure) from None

    @staticmethod
    def _flatten_messages(messages: List[Dict[str, str]]) -> str:
        return "\n".join(
            f"{str(message.get('role', 'user')).upper()}: "
            f"{message.get('content', '')}"
            for message in messages
        )
