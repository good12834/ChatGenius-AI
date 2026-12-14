import re


class QueryClassifier:
    WEB_KEYWORDS = [
        "latest", "today", "right now", "currently",
        "current", "breaking news", "recent news",
        "this week", "this month", "yesterday",
        "weather", "exchange rate", "bitcoin price",
        "stock price", "live score", "new release",
        "current version", "search online",
        "search the web", "look up online"
    ]

    RESEARCH_KEYWORDS = [
        "research", "in-depth", "in depth",
        "comprehensive report", "compare several",
        "compare multiple", "multiple sources",
        "pros and cons", "evaluate the evidence",
        "analyze the market", "market analysis",
        "detailed comparison", "investigate"
    ]

    CLOUD_KEYWORDS = [
        "use gemini", "use cloud", "cloud ai",
        "use google"
    ]

    LOCAL_KEYWORDS = [
        "use ollama", "local only", "offline",
        "keep this local", "do not use the internet",
        "don't use the internet"
    ]

    @staticmethod
    def _matches(text, keywords):
        return any(keyword in text for keyword in keywords)

    @staticmethod
    def _result(intent, provider, web_search, research, reason, confidence):
        return {
            "intent": intent,
            "provider": provider,
            "web_search": web_search,
            "research": research,
            "reason": reason,
            "confidence": confidence,
        }

    @classmethod
    def classify(cls, prompt, requested_mode="auto"):
        """Route a prompt with conservative, privacy-first rules.

        ``requested_mode`` lets the caller override automatic classification
        (auto, local, cloud, web, research). Privacy (local) requests always
        win, even when the message contains research or web-search keywords.

        ``confidence`` is a rule-based estimate, not a calibrated probability.
        """
        text = re.sub(r"\s+", " ", (prompt or "").lower()).strip()

        # Privacy rule: explicit local/private requests always win, even if
        # the message also contains research or web-search keywords. The app
        # must never silently send a private question to Gemini.
        if cls._matches(text, cls.LOCAL_KEYWORDS):
            return cls._result(
                "local", "ollama", False, False,
                "The prompt asks to keep the request local.", 0.95
            )

        # Explicit user override via requested_mode.
        if requested_mode == "local":
            return cls._result(
                "local", "ollama", False, False,
                "Manual local AI selection.", 0.95
            )
        if requested_mode == "cloud":
            return cls._result(
                "cloud", "gemini", False, False,
                "Manual Gemini selection.", 0.9
            )
        if requested_mode == "web":
            return cls._result(
                "web_search", "gemini", True, False,
                "Manual web search selection.", 0.9
            )
        if requested_mode == "research":
            return cls._result(
                "deep_research", "gemini", True, True,
                "Manual deep research selection.", 0.9
            )

        # requested_mode == "auto": classify automatically.
        if cls._matches(text, cls.RESEARCH_KEYWORDS):
            return cls._result(
                "deep_research", "gemini", True, True,
                "The prompt asks for multi-source research.", 0.8
            )

        if cls._matches(text, cls.CLOUD_KEYWORDS):
            return cls._result(
                "cloud", "gemini", False, False,
                "The prompt asks for Gemini or cloud AI.", 0.9
            )

        if cls._matches(text, cls.WEB_KEYWORDS):
            return cls._result(
                "web_search", "gemini", True, False,
                "The prompt asks for current or online information.", 0.75
            )

        return cls._result(
            "cloud", "gemini", False, False,
            "General questions route to fast cloud Gemini.", 0.7
        )
