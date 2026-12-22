import os
import sys
import unittest

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from config import Config  # noqa: E402

Config.SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
Config.JWT_SECRET_KEY = "test-jwt-secret-key-for-unit-tests"
Config.SECRET_KEY = "test-secret-key"

from app.orchestration.domain_classifier import (  # noqa: E402
    DOMAINS,
    DomainClassifier,
)


class DomainClassifierTests(unittest.TestCase):
    def test_data_domain_for_spreadsheet(self):
        result = DomainClassifier.classify("Analyze the CSV sales data")
        self.assertEqual(result.primary_domain, "data")
        self.assertIn("data", result.domains)
        self.assertEqual(result.task_kind, "analysis")

    def test_multi_domain_request(self):
        result = DomainClassifier.classify(
            "Research the latest topic and compare it with my uploaded "
            "document"
        )
        self.assertIn("research", result.domains)
        self.assertIn("document", result.domains)
        self.assertGreaterEqual(len(result.domains), 2)

    def test_repair_kind_boosts_coding(self):
        result = DomainClassifier.classify(
            "Find the cause of this Python error and repair it"
        )
        self.assertEqual(result.task_kind, "repair")
        self.assertIn("coding", result.domains)

    def test_general_fallback(self):
        result = DomainClassifier.classify("Hello there")
        self.assertEqual(result.domains, ["general"])
        self.assertEqual(result.scores["general"], 0.5)
        self.assertEqual(result.task_kind, "question")

    def test_approval_hint(self):
        self.assertTrue(
            DomainClassifier.classify(
                "delete the old report"
            ).requires_approval
        )
        self.assertFalse(
            DomainClassifier.classify(
                "summarize this pdf"
            ).requires_approval
        )

    def test_scores_are_ordered_and_documented(self):
        result = DomainClassifier.classify(
            "Research market trends and compare sources"
        )
        values = [result.scores[domain] for domain in result.domains]
        self.assertEqual(values, sorted(values, reverse=True))
        self.assertTrue(result.reasons)
        self.assertTrue(set(result.domains).issubset(set(DOMAINS)))
        payload = result.to_dict()
        self.assertEqual(payload["primary_domain"], result.primary_domain)


if __name__ == "__main__":
    unittest.main()
