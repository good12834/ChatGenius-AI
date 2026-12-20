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

from app.agents.multi_agent.agent_config import AgentConfig  # noqa: E402
from app.agents.multi_agent.agent_context import AgentContext  # noqa: E402
from app.agents.multi_agent.agent_registry import (  # noqa: E402
    AgentRegistry,
    build_default_registry,
)
from app.agents.multi_agent.agent_result import AgentResult  # noqa: E402
from app.agents.multi_agent.base_agent import BaseAgent  # noqa: E402


class FakeAgent(BaseAgent):
    def __init__(
        self,
        name,
        capabilities=(),
        priority=0,
        enabled=True,
        answer=None,
        match_keywords=(),
        permissions=(),
    ):
        super().__init__(
            AgentConfig(
                name=name,
                capabilities=list(capabilities),
                match_keywords=list(match_keywords),
                permissions=list(permissions),
                priority=priority,
                enabled=enabled,
            )
        )
        self.answer = answer or f"{name} answer"
        self.calls = []

    def handle(self, context):
        self.calls.append(context.message)
        return AgentResult(
            agent=self.name, success=True, answer=self.answer
        )


def context(message="hello"):
    return AgentContext(user_id=1, message=message)


class AgentRegistryTests(unittest.TestCase):
    def test_register_get_and_duplicate(self):
        registry = AgentRegistry()
        agent = registry.register(FakeAgent("alpha", ["code"]))

        self.assertIs(registry.get("alpha"), agent)
        self.assertIn("alpha", registry)
        self.assertEqual(len(registry), 1)
        self.assertEqual(registry.names, ["alpha"])

        with self.assertRaises(ValueError):
            registry.register(FakeAgent("alpha"))

        replacement = FakeAgent("alpha", ["research"])
        registry.register(replacement, replace=True)
        self.assertIs(registry.get("alpha"), replacement)

    def test_unregister_and_require(self):
        registry = AgentRegistry()
        registry.register(FakeAgent("alpha"))

        with self.assertRaises(KeyError):
            registry.require("missing")

        self.assertTrue(registry.unregister("alpha"))
        self.assertFalse(registry.unregister("alpha"))
        self.assertIsNone(registry.get("alpha"))

    def test_all_sorts_and_filters(self):
        registry = AgentRegistry()
        registry.register(FakeAgent("low", priority=1))
        registry.register(FakeAgent("high", priority=9))
        registry.register(FakeAgent("disabled", enabled=False))

        self.assertEqual(
            [agent.name for agent in registry.all()], ["high", "low"]
        )
        self.assertEqual(
            [agent.name for agent in registry.all(enabled_only=False)],
            ["high", "low", "disabled"],
        )

    def test_find_by_capability(self):
        registry = AgentRegistry()
        registry.register(FakeAgent("alpha", ["code", "debug"]))
        registry.register(FakeAgent("beta", ["research"]))

        self.assertEqual(
            [agent.name for agent in registry.find_by_capability("code")],
            ["alpha"],
        )
        self.assertEqual(registry.find_by_capability(""), [])

    def test_best_match_and_ties(self):
        registry = AgentRegistry()
        registry.register(FakeAgent("alpha", ["python"], priority=1))
        registry.register(FakeAgent("beta", ["python"], priority=5))
        registry.register(FakeAgent("gamma", ["weather"]))

        agent, score = registry.best_match(context("python question"))
        self.assertEqual(agent.name, "beta")
        self.assertEqual(score, 0.5)

        agent, score = registry.best_match(context("nothing relevant"))
        self.assertIsNone(agent)
        self.assertEqual(score, 0.0)

    def test_select_orders_and_limits(self):
        registry = AgentRegistry()
        registry.register(FakeAgent("one", ["python"]))
        registry.register(FakeAgent("two", ["python", "code"]))

        selected = registry.select(context("python code"))
        self.assertEqual(selected[0][0].name, "two")
        self.assertEqual(len(registry.select(context("python code"), limit=1)), 1)
        self.assertEqual(registry.select(context("unmatched")), [])

    def test_default_registry_has_all_specialists(self):
        registry = build_default_registry()
        self.assertEqual(
            registry.names,
            [
                "browser",
                "coding",
                "data",
                "document",
                "knowledge",
                "memory",
                "planning",
                "research",
            ],
        )
        self.assertEqual(len(registry.to_list()), 8)

    def test_config_registers_identity_capabilities_tools_and_permissions(
        self,
    ):
        config = AgentConfig(
            name="research",
            display_name="Research Agent",
            capabilities=["web-search", "source extraction"],
            match_keywords=["research"],
            allowed_tools=["gemini_search", "gemini_search", "web_search"],
            permissions=["web", "Web", "unknown_permission"],
        )

        self.assertEqual(
            config.capabilities, ["web_search", "source_extraction"]
        )
        self.assertEqual(
            config.supported_tools, ["gemini_search", "web_search"]
        )
        # Unknown permissions are dropped, known ones deduplicated.
        self.assertEqual(config.permissions, ["web"])
        self.assertEqual(config.display_name, "Research Agent")

        default = AgentConfig(name="data")
        self.assertEqual(default.display_name, "Data Agent")

    def test_default_catalog_declares_every_agent(self):
        catalog = build_default_registry().catalog()

        self.assertEqual(len(catalog), 8)
        research = catalog["research"]
        self.assertEqual(research["name"], "Research Agent")
        self.assertIn("web_search", research["capabilities"])
        self.assertIn("web_search", research["supported_tools"])
        self.assertIn("web", research["permissions"])

        for entry in catalog.values():
            for key in (
                "name",
                "description",
                "capabilities",
                "supported_tools",
                "permissions",
            ):
                self.assertIn(key, entry)
            self.assertTrue(entry["capabilities"])
            self.assertTrue(entry["permissions"])

    def test_find_by_permission(self):
        registry = build_default_registry()

        self.assertEqual(
            [agent.name for agent in registry.find_by_permission("memory")],
            ["memory"],
        )
        self.assertEqual(registry.find_by_permission(""), [])

    def test_match_keywords_drive_relevance(self):
        registry = AgentRegistry()
        registry.register(
            FakeAgent(
                "alpha",
                capabilities=["formal_capability"],
                match_keywords=["research"],
            )
        )

        agent, score = registry.best_match(context("research this topic"))
        self.assertEqual(agent.name, "alpha")
        self.assertGreater(score, 0)

        agent, _ = registry.best_match(context("formal capability"))
        self.assertIsNone(agent)


if __name__ == "__main__":
    unittest.main()
