class ResponseService:
    """Normalises provider results into one React-friendly response shape."""

    @staticmethod
    def format(
        result,
        *,
        user_message,
        assistant_message,
        elapsed_ms,
        tools,
        requested_model,
    ):
        classification = result.get("classification") or {}
        sources = result.get("sources") or []
        citations = result.get("citations") or []

        rich_assistant = {
            **assistant_message.to_dict(),
            "sources": sources,
            "citations": citations,
            "grounded": bool(result.get("grounded", False)),
            "search_provider": result.get("search_provider"),
            "research_result": result if result.get("research_mode") else None,
        }

        return {
            "success": True,
            "conversation_id": assistant_message.conversation_id,
            "user_message": user_message.to_dict(),
            "assistant_message": rich_assistant,
            "model": requested_model,
            "provider": result.get("provider"),
            "model_name": result.get("model"),
            "intent": classification.get("intent"),
            "classification": classification,
            "grounded": bool(result.get("grounded", False)),
            "sources": sources,
            "citations": citations,
            "search_queries": result.get("search_queries") or [],
            "search_suggestions": result.get("search_suggestions") or [],
            "evidence_level": result.get("evidence_level"),
            "research_mode": bool(result.get("research_mode", False)),
            "verification_status": result.get("verification_status"),
            "search_provider": result.get("search_provider"),
            "tools": tools,
            "response_time_ms": elapsed_ms,
        }
