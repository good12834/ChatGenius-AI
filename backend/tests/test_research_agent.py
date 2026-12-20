import os
import sys
import unittest
from unittest.mock import patch

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from config import Config  # noqa: E402

Config.SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
Config.JWT_SECRET_KEY = "test-jwt-secret-key-for-unit-tests"
Config.SECRET_KEY = "test-secret-key"

from app.agents.intelligence_router import IntelligenceRouter  # noqa: E402
from app.agents.multi_agent.agent_context import AgentContext  # noqa: E402
from app.agents.multi_agent.specialized.research_agent import (  # noqa: E402
    ResearchAgent,
)
from app.services.research_service import ResearchService  # noqa: E402

REPORT = {
    "provider": "gemini",
    "model": "gemini-mock",
    "answer": (
        "Python 3.14 was released in 2025 [1]. "
        "However, one source says it shipped in October [1] while another "
        "says December [2]. "
        "It also includes several smaller improvements that are not backed "
        "by any citation here."
    ),
    "grounded": True,
    "sources": [
        {
            "title": "Official notes",
            "url": "https://docs.python.org/3.14/whatsnew?utm_source=x",
            "domain": "docs.python.org",
        },
        {
            "title": "Official notes duplicate",
            "url": "https://docs.python.org/3.14/whatsnew/",
            "domain": "docs.python.org",
        },
        {
            "title": "News",
            "url": "https://news.example.com/story",
            "domain": "news.example.com",
        },
    ],
    "citations": [
        {
            "title": "Official notes",
            "url": "https://docs.python.org/3.14/whatsnew",
            "cited_text": "Python 3.14 was released.",
        },
        {
            "title": "Unknown source",
            "url": "https://bogus.example/x",
            "cited_text": "Something unverifiable.",
        },
    ],
    "search_queries": ["python 3.14 release"],
    "evidence_level": None,
}


def context(message="research python 3.14"):
    return AgentContext(user_id=1, message=message)


class ResearchAgentTests(unittest.TestCase):
    def setUp(self):
        self.agent = ResearchAgent()

    def test_registration(self):
        self.assertEqual(self.agent.name, "research")
        self.assertEqual(
            self.agent.config.display_name, "Research Agent"
        )
        self.assertIn("web_search", self.agent.capabilities)
        self.assertIn("web", self.agent.config.permissions)
        self.assertGreater(self.agent.can_handle(context()), 0)
        self.assertEqual(self.agent.can_handle(context("write a poem")), 0)

    def test_grounded_research_is_analyzed(self):
        with patch.object(
            ResearchService, "research", return_value=REPORT
        ):
            result = self.agent.run(context())

        self.assertTrue(result.success)
        data = result.data

        self.assertEqual(data["search_provider_used"], "gemini_research")
        self.assertEqual(result.tools_used, ["research"])

        # Duplicate URLs are removed.
        self.assertEqual(
            [source["url"] for source in data["sources"]],
            [
                "https://docs.python.org/3.14/whatsnew",
                "https://news.example.com/story",
            ],
        )

        # Citations are checked against the returned sources.
        self.assertEqual(
            data["citation_verification"],
            {"total": 2, "verified": 1, "unverified": 1},
        )
        self.assertEqual(
            data["verification_status"], "partial_citation_verification"
        )
        self.assertFalse(data["citations"][1]["verified"])

        # Claims map inline markers to sources.
        self.assertEqual(len(data["claims"]), 2)
        self.assertEqual(data["claims"][0]["citation_indices"], [1])
        self.assertEqual(
            data["claims"][0]["sources"],
            ["https://docs.python.org/3.14/whatsnew"],
        )
        self.assertEqual(len(data["uncited_claims"]), 1)

        # Contrastive language across two sources is flagged for review.
        self.assertEqual(len(data["potential_conflicts"]), 1)
        self.assertEqual(
            data["potential_conflicts"][0]["signal"],
            "contrastive_language",
        )

        self.assertEqual(data["evidence_level"], "two_domains")
        self.assertEqual(data["independent_domain_count"], 2)
        self.assertTrue(data["key_points"])
        self.assertEqual(data["summary"], REPORT["answer"][:2000])
        self.assertEqual(data["search_queries"], ["python 3.14 release"])

    def test_router_fallback_when_grounding_is_unavailable(self):
        router_report = {
            "provider": "gemini",
            "model": "gemini-mock",
            "answer": "A routed answer without citations.",
            "grounded": True,
            "sources": [
                {"title": "A", "url": "https://a.example/page"}
            ],
        }
        with patch.object(
            ResearchService,
            "research",
            side_effect=RuntimeError("429 RESOURCE_EXHAUSTED"),
        ), patch.object(
            IntelligenceRouter, "generate", return_value=router_report
        ) as router:
            result = self.agent.run(context())

        self.assertTrue(result.success)
        self.assertEqual(
            result.data["search_provider_used"], "intelligence_router"
        )
        self.assertEqual(result.tools_used, ["research", "intelligence_router"])
        self.assertEqual(
            result.data["verification_status"], "no_citations"
        )
        self.assertEqual(
            result.data["evidence_level"], "single_domain"
        )
        router.assert_called_once()

    def test_every_source_failing_returns_a_safe_failure(self):
        with patch.object(
            ResearchService,
            "research",
            side_effect=RuntimeError("provider detail 429"),
        ), patch.object(
            IntelligenceRouter,
            "generate",
            side_effect=RuntimeError("router detail 500"),
        ):
            result = self.agent.run(context())

        self.assertFalse(result.success)
        self.assertIn("unavailable", result.error.lower())
        self.assertNotIn("429", result.error)
        self.assertNotIn("500", result.error)

    def test_empty_sources_mark_no_evidence(self):
        report = {
            "answer": "No sources were found.",
            "sources": [],
            "citations": [],
        }
        with patch.object(
            ResearchService, "research", return_value=report
        ):
            result = self.agent.run(context())

        self.assertTrue(result.success)
        self.assertEqual(result.data["evidence_level"], "no_citations")
        self.assertEqual(
            result.data["verification_status"], "no_citations"
        )
        self.assertFalse(result.data["grounded"])


if __name__ == "__main__":
    unittest.main()
