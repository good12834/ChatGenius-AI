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

from dataclasses import dataclass, field
from typing import Any, Dict, Iterator, List, Optional

from flask import current_app

from app.agents.ai_router import UnifiedAIRouter
from app.agents.query_classifier import QueryClassifier
from app.services import ollama_service
from app.services.gemini_service import GeminiService, DEFAULT_MODEL as GEMINI_DEFAULT_MODEL


@dataclass
class RouteDecision:
    """Effective provider route for an agent turn."""

    mode: str = "cloud"  # auto | local | cloud | web | research
    provider: str = "gemini"  # ollama | gemini
    model_name: Optional[str] = None
    classification: Dict[str, Any] = field(default_factory=dict)
    model_override: Optional[str] = None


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
                effective_mode = mapped_mode
                if (
                    effective_mode in ("cloud", "web", "research")
                    and not gemini_enabled
                    and not classification.get("web_search")
                ):
                    effective_mode = "local"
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

            provider = "ollama" if effective_mode == "local" else "gemini"
            classification["provider"] = provider
            model_override = None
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

        model_name = model_override or self.default_model(provider)
        return RouteDecision(
            mode=effective_mode,
            provider=provider,
            model_name=model_name,
            classification=classification,
            model_override=model_override,
        )

    @staticmethod
    def default_model(provider: str) -> str:
        if provider == "ollama":
            return (
                current_app.config.get("OLLAMA_DEFAULT_MODEL")
                or ollama_service.DEFAULT_MODEL
            )
        return current_app.config.get("GEMINI_MODEL", GEMINI_DEFAULT_MODEL)

    def generate_answer(
        self,
        prompt: str,
        *,
        mode: str = "cloud",
        context: Optional[str] = None,
        model_override: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Generate a complete answer via the intelligence router."""
        requested = model_override or mode or "auto"
        result = UnifiedAIRouter.generate(prompt, requested, context=context)
        return result

    def generate_messages(
        self,
        messages: List[Dict[str, str]],
        *,
        provider: str,
        model: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Non-streaming completion used to decide on model-driven tools."""
        if provider == "ollama":
            model_name = model or self.default_model("ollama")
            response = ollama_service.client.chat(
                model=model_name,
                messages=messages,
                options=ollama_service._build_options(0.7),
                stream=False,
            )
            content = (
                getattr(getattr(response, "message", None), "content", None)
                or ""
            )
            return {
                "content": content,
                "provider": "ollama",
                "model": model_name,
            }

        prompt = self._flatten_messages(messages)
        result = GeminiService.generate_response(prompt)
        return {
            "content": result.get("answer", ""),
            "provider": "gemini",
            "model": result.get("model", model or self.default_model("gemini")),
        }

    def stream_messages(
        self,
        messages: List[Dict[str, str]],
        *,
        provider: str,
        model: Optional[str] = None,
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
        for _model_name, text in GeminiService.stream_response(prompt):
            if text:
                yield text

    @staticmethod
    def _flatten_messages(messages: List[Dict[str, str]]) -> str:
        return "\n".join(
            f"{str(message.get('role', 'user')).upper()}: "
            f"{message.get('content', '')}"
            for message in messages
        )
