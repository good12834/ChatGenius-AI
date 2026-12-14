from app.agents.query_classifier import QueryClassifier


class ToolRegistry:
    """Catalogues the tools the unified assistant can use."""

    TOOLS = {
        "ollama": "Local model for private, general and code questions.",
        "gemini": "Cloud model for general questions.",
        "google_search": "Grounded search for current information.",
        "weather_api": "Live current conditions and forecast.",
        "news_search": "Current news headlines and sources.",
        "research_agent": "Multi-source research with evidence levels.",
        "document_rag": "Retrieval from files attached to the conversation.",
        "memory": "Recent conversation history for follow-up questions.",
    }
    @staticmethod
    def available():
        return [
            {"name": name, "description": description}
            for name, description in ToolRegistry.TOOLS.items()
        ]

    @staticmethod
    def detect(prompt, has_documents=False, has_history=False):
        """Tools relevant to a prompt, before a provider is chosen."""
        classification = QueryClassifier.classify(prompt)
        tools = []

        if classification["research"]:
            tools.append("research_agent")
        elif classification["web_search"]:
            tools.append("google_search")

        if has_documents:
            tools.append("document_rag")
        if has_history:
            tools.append("memory")

        return tools

    @staticmethod
    def used(classification, result, has_documents=False, has_history=False):
        """Tools actually used, derived from the provider result."""
        tools = []

        search_provider = result.get("search_provider")
        if search_provider == "open-meteo":
            tools.append("weather_api")
        elif search_provider == "google_news":
            tools.append("news_search")
        elif classification.get("web_search"):
            tools.append("google_search")

        if classification.get("research") and result.get("research_mode"):
            tools.append("research_agent")
        if has_documents:
            tools.append("document_rag")
        if has_history:
            tools.append("memory")

        tools.append(
            "ollama" if result.get("provider") == "ollama" else "gemini"
        )
        return tools
