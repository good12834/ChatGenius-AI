from app.agents.intelligence_router import IntelligenceRouter
from app.agents.query_classifier import QueryClassifier
from app.services.chat_response_service import ChatResponseService


class ChatOrchestrator:
    """Unified chat orchestrator that decides the AI provider and generates responses."""

    def __init__(self):
        self.classifier = QueryClassifier
        self.response_service = ChatResponseService()

    def process_message(self, message, provider="auto", history=None):
        # "provider" from the chat API is used as the requested mode.
        result = IntelligenceRouter.generate(
            message, mode=provider, context=None
        )
        classification = result.get("classification", {})
        return {
            "success": True,
            "answer": result.get("answer", ""),
            "provider": result.get("provider", "ollama"),
            "mode": result.get("mode", provider),
            "sources": result.get("sources", []),
            "reason": classification.get("reason"),
        }

    def stream_message(self, message, provider="auto", history=None):
        """Route and stream text chunks from the selected AI provider.

        For web and research modes, the complete answer is generated first
        then sent as one SSE chunk. For local and cloud modes, tokens are
        streamed one by one.

        Returns (selected_provider, selected_mode, generator).
        """
        classification = self.classifier.classify(
            message, requested_mode=provider
        )
        selected_provider = classification["provider"]
        selected_mode = provider

        if classification.get("web_search") or classification.get("research"):
            # Web/research: generate the complete answer first, then yield it
            # as a single token chunk so the UI can display sources.
            result = IntelligenceRouter.generate(
                message, mode=provider, context=None
            )
            answer = result.get("answer", "") or ""

            def _generator():
                yield answer

            return selected_provider, selected_mode, _generator()

        selected_provider, generator = self.response_service.stream_generate(
            message=message,
            provider=provider,
            history=history,
        )
        return selected_provider, selected_mode, generator