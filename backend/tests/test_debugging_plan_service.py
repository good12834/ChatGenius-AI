import json
import os
import sys
import tempfile
import unittest

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from config import Config  # noqa: E402

Config.SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
Config.JWT_SECRET_KEY = "test-jwt-secret-key-for-unit-tests"
Config.SECRET_KEY = "test-secret-key"

from app import create_app  # noqa: E402
from app.models import User  # noqa: E402
from app.services.debugging_plan_service import (  # noqa: E402
    NEEDS_EVIDENCE,
    READY_FOR_REVIEW,
    DebuggingPlanGenerator,
)
from extensions import db  # noqa: E402

FILES = {
    "app/__init__.py": "",
    "app/calc.py": "def divide(a, b):\n    return a / b\n",
    "app/web.py": (
        "import requests_toolbelt\n\n"
        "def fetch():\n"
        "    return requests_toolbelt.get()\n"
    ),
    "app/routes.py": (
        "from app.calc import divide\n\n"
        "def handle():\n"
        "    return divide(1, 0)\n"
    ),
    "tests/test_calc.py": (
        "from app.calc import divide\n\n"
        "def test_divide():\n"
        "    assert divide(1, 0) == 0\n"
    ),
}

CALC_ERROR = """Traceback (most recent call last):
  File "C:\\project\\app\\routes.py", line 4, in handle
    return divide(1, 0)
  File "C:\\project\\app\\calc.py", line 2, in divide
    return a / b
ZeroDivisionError: division by zero
"""

MISSING_MODULE = """Traceback (most recent call last):
  File "C:\\project\\app\\web.py", line 4, in fetch
    return requests_toolbelt.get()
ModuleNotFoundError: No module named 'requests_toolbelt'
"""


class DebuggingPlanTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = self.temp_dir.name
        for relative, content in FILES.items():
            path = os.path.join(self.root, relative)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(content)

        self.app = create_app()
        self.app.config.update(
            TESTING=True,
            SQLALCHEMY_DATABASE_URI="sqlite:///:memory:",
            JWT_SECRET_KEY="test-jwt-secret-key-for-unit-tests",
            SECRET_KEY="test-secret-key",
        )
        self.ctx = self.app.app_context()
        self.ctx.push()
        db.drop_all()
        db.create_all()

        self.user = User(
            name="alice",
            email="alice@example.com",
            password_hash="hashed",
            is_active=True,
        )
        self.other = User(
            name="bob",
            email="bob@example.com",
            password_hash="hashed",
            is_active=True,
        )
        db.session.add_all([self.user, self.other])
        db.session.commit()

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        self.ctx.pop()
        self.temp_dir.cleanup()

    def generator(self):
        return DebuggingPlanGenerator(self.root)

    def test_code_fix_plan(self):
        plan = self.generator().generate(CALC_ERROR)
        payload = plan.to_dict()

        self.assertEqual(payload["status"], READY_FOR_REVIEW)
        self.assertTrue(payload["root_cause_id"].startswith("rc_"))
        self.assertEqual(payload["error_type"], "ZeroDivisionError")

        top = payload["strategies"][0]
        self.assertIn("app/calc.py", top["title"])
        self.assertGreaterEqual(top["confidence"], 0.5)
        self.assertIn(top["risk"], ("medium", "high"))
        self.assertIn("app/calc.py", top["affected_files"])
        self.assertTrue(top["evidence"])
        self.assertTrue(top["verification"])

        orders = [step["order"] for step in top["steps"]]
        self.assertEqual(orders, sorted(orders))
        depends = set()
        for step in top["steps"]:
            self.assertTrue(set(step["depends_on"]).issubset(depends))
            depends.add(step["order"])
            if step["kind"] in ("modify", "execute"):
                self.assertTrue(step["requires_approval"])
            else:
                self.assertFalse(step["requires_approval"])

        self.assertTrue(payload["metadata"]["read_only"])
        self.assertGreater(payload["metadata"]["requires_approval_steps"], 0)
        json.dumps(payload)

    def test_import_error_plan(self):
        plan = self.generator().generate(MISSING_MODULE)
        top = plan.to_dict()["strategies"][0]

        self.assertIn("missing module", top["title"].lower())
        self.assertEqual(top["risk"], "low")
        self.assertIn("app/web.py", top["affected_files"])
        self.assertTrue(
            any("requests_toolbelt" in item for item in top["evidence"])
        )

    def test_reproduction_status_changes_confidence(self):
        reproduced = self.generator().generate(
            CALC_ERROR, reproduction={"status": "reproduced"}
        )
        unconfirmed = self.generator().generate(
            CALC_ERROR, reproduction={"status": "not_reproduced"}
        )

        self.assertGreater(
            reproduced.strategies[0].confidence,
            unconfirmed.strategies[0].confidence,
        )
        self.assertIn(
            "unconfirmed",
            unconfirmed.strategies[0].rationale.lower(),
        )

    def test_without_repository_needs_evidence(self):
        plan = DebuggingPlanGenerator().generate(CALC_ERROR)
        payload = plan.to_dict()

        self.assertEqual(payload["status"], NEEDS_EVIDENCE)
        self.assertIn(
            "gather evidence",
            payload["strategies"][0]["title"].lower(),
        )
        json.dumps(payload)

    def test_plan_is_read_only(self):
        before = {}
        for relative in FILES:
            with open(
                os.path.join(self.root, relative), encoding="utf-8"
            ) as handle:
                before[relative] = handle.read()

        self.generator().generate(CALC_ERROR)

        for relative, content in before.items():
            with open(
                os.path.join(self.root, relative), encoding="utf-8"
            ) as handle:
                self.assertEqual(handle.read(), content, relative)

    def test_persistence_and_ownership(self):
        plan = self.generator().generate(CALC_ERROR)

        plan_id = DebuggingPlanGenerator.persist(
            plan, user_id=self.user.id
        )
        self.assertIsNotNone(plan_id)

        loaded = DebuggingPlanGenerator.load(plan_id, self.user.id)
        self.assertEqual(loaded["error_type"], "ZeroDivisionError")
        self.assertEqual(
            loaded["plan"]["strategies"][0]["confidence"],
            round(plan.strategies[0].confidence, 2),
        )

        self.assertIsNone(
            DebuggingPlanGenerator.load(plan_id, self.other.id)
        )


if __name__ == "__main__":
    unittest.main()
