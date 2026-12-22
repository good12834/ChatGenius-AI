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

from app.orchestration.agent_capability_registry import (  # noqa: E402
    AgentCapabilityRegistry,
)
from app.orchestration.domain_classifier import DOMAINS  # noqa: E402


class AgentCapabilityRegistryTests(unittest.TestCase):
    def setUp(self):
        self.registry = AgentCapabilityRegistry()

    def test_all_agents_expose_capabilities(self):
        entries = self.registry.all()
        self.assertEqual(len(entries), 8)
        for entry in entries:
            self.assertTrue(entry.capabilities)
            self.assertTrue(entry.display_name)

    def test_get(self):
        entry = self.registry.get("research")
        self.assertIsNotNone(entry)
        self.assertEqual(entry.display_name, "Research Agent")
        self.assertIn("web_search", entry.capabilities)
        self.assertIsNone(self.registry.get("missing"))

    def test_find_by_capability(self):
        names = [
            entry.name
            for entry in self.registry.find_by_capability("web_navigation")
        ]
        self.assertEqual(names, ["browser"])

        self.assertEqual(
            [entry.name for entry in self.registry.find_by_capability(
                "memory_recall"
            )],
            ["memory"],
        )
        self.assertEqual(self.registry.find_by_capability(""), [])

    def test_for_domain(self):
        self.assertIn(
            "research",
            [entry.name for entry in self.registry.for_domain("research")],
        )
        self.assertEqual(
            len(self.registry.for_domain("general")), 8
        )

    def test_domain_map(self):
        mapping = self.registry.domain_map()
        self.assertEqual(set(mapping), set(DOMAINS))
        for domain, agents in mapping.items():
            self.assertTrue(agents, domain)


if __name__ == "__main__":
    unittest.main()
