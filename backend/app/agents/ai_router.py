import logging

from app.agents.intelligence_router import IntelligenceRouter
from app.agents.query_classifier import QueryClassifier
from app.services import ollama_service

logger = logging.getLogger(__name__)

# Phase 7.9.2 hybrid route (/api/ai/hybrid/chat).
SUPPORTED_PROVIDERS = ("auto", "ollama", "gemini")

# Unified assistant model choices (/api/chat).
SUPPORTED_MODELS = ("auto", "gemini", "cloud", "local", "ollama")


class AIRouter:
    """Phase 7.9.2 compatibility router for the hybrid endpoint."""

    @staticmethod
    def route_request(prompt, provider="auto"):
        selection = (provider or "auto").strip().lower()

        if selection not in SUPPORTED_PROVIDERS:
            raise ValueError("Invalid AI provider.")

        mode = {
            "auto": "auto",
            "ollama": "local",
            "gemini": "cloud",
        }[selection]

        return IntelligenceRouter.generate(prompt, mode)


class UnifiedAIRouter:
    """Maps a UI model choice to the Phase 7.9 routing layer."""

    @staticmethod
    def generate(
        prompt,
        requested_model="auto",
        context=None,
        allow_fallback=None,
    ):
        selection = (requested_model or "auto").strip().lower()

        if selection in ("gemini", "cloud"):
            return IntelligenceRouter.generate(
                prompt,
                "cloud",
                context=context,
                allow_fallback=allow_fallback,
            )
        if selection in ("local", "ollama"):
            return IntelligenceRouter.generate(
                prompt,
                "local",
                context=context,
                allow_fallback=allow_fallback,
            )
        if selection in ("web", "research"):
            return IntelligenceRouter.generate(
                prompt,
                selection,
                context=context,
                allow_fallback=allow_fallback,
            )
        if selection == "auto":
            return IntelligenceRouter.generate(
                prompt,
                "auto",
                context=context,
                allow_fallback=allow_fallback,
            )

        return UnifiedAIRouter._specific_local_model(
            prompt, context, requested_model
        )

    @staticmethod
    def _specific_local_model(prompt, context, model):
        """Honour an explicit Ollama model key from the model selector."""
        request_prompt = prompt
        if context:
            request_prompt = f"{context}\n\nCurrent question:\n{prompt}"

        result = ollama_service.generate_response(
            messages=[{"role": "user", "content": request_prompt}],
            model=model,
        )

        classification = QueryClassifier.classify(prompt)
        classification.update({
            "intent": "local",
            "provider": "ollama",
            "web_search": False,
            "research": False,
            "reason": "A specific local Ollama model was selected.",
        })

        return {
            "success": True,
            "provider": "ollama",
            "model": result["model"],
            "answer": result["content"],
            "grounded": False,
            "sources": [],
            "classification": classification,
        }
