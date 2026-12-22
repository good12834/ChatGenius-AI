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
    DebugStep,
    DebuggingPlan,
    DebuggingPlanGenerator,
    FixStrategy,
)
from app.services.patch_proposal_service import (  # noqa: E402
    PatchProposalService,
)
from app.services.plan_to_patch_service import (  # noqa: E402
    PlanToPatchService,
)
from extensions import db  # noqa: E402

FILES = {
    "app/__init__.py": "",
    "app/calc.py": (
        "from app.helper import clamp\n\ndef divide(a, b):\n    return a / b\n"
    ),
    "app/helper.py": "def clamp(value):\n    return value\n",
    "app/unrelated.py": "OTHER = 1\n",
    ".env": "SECRET=abc\n",
}

ERROR = """Traceback (most recent call last):
  File "C:\\project\\app\\calc.py", line 4, in divide
    return a / b
ZeroDivisionError: division by zero
"""

FIXED_CALC = (
    "from app.helper import clamp\n\n"
    "def divide(a, b):\n"
    "    if b == 0:\n        return clamp(0)\n"
    "    return a / b\n"
)
FIXED_HELPER = "def clamp(value):\n    return 0 if value is None else value\n"


def patch_payload(files):
    return json.dumps({
        "summary": "Fix the divide bug",
        "reasoning": "Guard the divisor.",
        "files": [
            {
                "path": path,
                "operation": "update",
                "content": content,
                "description": f"Change {path}",
            }
            for path, content in files
        ],
    })


def make_plan(status="ready_for_review"):
    return DebuggingPlan(
        status=status,
        error_type="ZeroDivisionError",
        error_message="division by zero",
        root_cause_id="rc_1_test",
        reproduction_status="reproduced",
        strategies=[
            FixStrategy(
                title="Fix the failing code path in app/calc.py",
                confidence=0.8,
                affected_files=["app/calc.py", "app/helper.py"],
                steps=[
                    DebugStep(
                        order=1,
                        action="Inspect app/calc.py",
                        kind="inspect",
                        target="app/calc.py",
                    ),
                    DebugStep(
                        order=2,
                        action="Prepare a patch for app/calc.py",
                        kind="modify",
                        target="app/calc.py",
                        requires_approval=True,
                        depends_on=[1],
                    ),
                    DebugStep(
                        order=3,
                        action="Harden app/helper.py",
                        kind="modify",
                        target="app/helper.py",
                        requires_approval=True,
                        depends_on=[2],
                    ),
                ],
                verification=["Run tests/test_calc.py"],
            )
        ],
    )


class PlanToPatchTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = self.temp_dir.name
        for relative, content in FILES.items():
            path = os.path.join(self.root, relative)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(content)

        PatchProposalService.reset()

        self.app = create_app()
        self.app.config.update(
            TESTING=True,
            SQLALCHEMY_DATABASE_URI="sqlite:///:memory:",
            JWT_SECRET_KEY="test-jwt-secret-key-for-unit-tests",
            SECRET_KEY="test-secret-key",
            AGENT_REPOSITORY_ROOT=self.root,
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
        db.session.add(self.user)
        db.session.commit()

    def tearDown(self):
        PatchProposalService.reset()
        db.session.remove()
        db.drop_all()
        self.ctx.pop()
        self.temp_dir.cleanup()

    def read(self, relative):
        with open(
            os.path.join(self.root, relative), encoding="utf-8"
        ) as handle:
            return handle.read()

    def generate(self, plan, generate_fn, **kwargs):
        return PlanToPatchService(self.root).generate(
            plan,
            error_text=ERROR,
            generate_fn=generate_fn,
            user_id=self.user.id,
            **kwargs,
        )

    def test_prepares_linked_proposal_without_applying(self):
        result = self.generate(
            make_plan(),
            lambda prompt: patch_payload([
                ("app/calc.py", FIXED_CALC),
                ("app/helper.py", FIXED_HELPER),
            ]),
        )
        payload = result.to_dict()

        self.assertEqual(payload["status"], "prepared", payload["reason"])
        self.assertTrue(payload["proposal_id"].startswith("pp_"))
        self.assertFalse(payload["reused"])
        self.assertTrue(payload["requires_approval"])
        self.assertIn("a/app/calc.py", payload["diff"])
        self.assertIn("a/app/helper.py", payload["diff"])

        trace = {
            item["path"]: item for item in payload["traceability"]
        }
        self.assertEqual(set(trace), {"app/calc.py", "app/helper.py"})
        self.assertTrue(trace["app/calc.py"]["linked"])
        self.assertTrue(trace["app/helper.py"]["linked"])
        self.assertEqual(
            [step["order"] for step in trace["app/calc.py"]["steps"]],
            [1, 2],
        )

        proposal = PatchProposalService.get(
            payload["proposal_id"], self.user.id
        )
        self.assertEqual(proposal.status, "pending")

        # Generation never executes patches.
        self.assertIn("return a / b", self.read("app/calc.py"))
        self.assertEqual(self.read("app/helper.py"), FILES["app/helper.py"])

    def test_insufficient_evidence_is_refused(self):
        calls = []

        def generate(prompt):
            calls.append(prompt)
            return ""

        result = self.generate(make_plan(status="needs_evidence"), generate)

        self.assertEqual(result.status, "needs_evidence")
        self.assertEqual(calls, [])
        self.assertIsNone(result.proposal_id)

    def test_scope_violation(self):
        result = self.generate(
            make_plan(),
            lambda prompt: patch_payload([
                ("app/unrelated.py", "OTHER = 2\n")
            ]),
        )

        self.assertEqual(result.status, "needs_review")
        self.assertEqual(result.scope_violations, ["app/unrelated.py"])
        self.assertIsNone(result.proposal_id)
        self.assertEqual(self.read("app/unrelated.py"), "OTHER = 1\n")

    def test_duplicate_generation_reuses_the_proposal(self):
        plan = make_plan()
        plan_id = DebuggingPlanGenerator.persist(
            plan, user_id=self.user.id
        )

        generate = lambda prompt: patch_payload([  # noqa: E731
            ("app/calc.py", FIXED_CALC),
        ])

        first = self.generate(plan, generate, plan_id=plan_id)
        second = self.generate(plan, generate, plan_id=plan_id)

        self.assertEqual(first.status, "prepared")
        self.assertEqual(second.status, "prepared")
        self.assertTrue(second.reused)
        self.assertEqual(first.proposal_id, second.proposal_id)

        from app.models import DebuggingPlanRecord

        record = db.session.get(DebuggingPlanRecord, plan_id)
        stored = record.plan["patch_proposal"]
        self.assertEqual(stored["proposal_id"], first.proposal_id)
        self.assertEqual(stored["status"], "pending")

    def test_invalid_model_output(self):
        result = self.generate(make_plan(), lambda prompt: "not json")
        self.assertEqual(result.status, "failed")
        self.assertIn("Invalid patch set", result.reason)

    def test_protected_file_is_rejected(self):
        result = self.generate(
            make_plan(),
            lambda prompt: patch_payload([(".env", "SECRET=changed\n")]),
        )
        self.assertEqual(result.status, "failed")
        self.assertIn("protected", result.reason.lower())

    def test_missing_repository(self):
        result = PlanToPatchService(None).generate(
            make_plan(),
            error_text=ERROR,
            generate_fn=lambda prompt: "",
            user_id=self.user.id,
        )
        self.assertEqual(result.status, "failed")
        self.assertIn("No repository", result.reason)


if __name__ == "__main__":
    unittest.main()
