import json
import os
import sys
import tempfile
import threading
import unittest

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from config import Config  # noqa: E402

Config.SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
Config.JWT_SECRET_KEY = "test-jwt-secret-key-for-unit-tests"
Config.SECRET_KEY = "test-secret-key"

from app import create_app  # noqa: E402
from app.models import RepairIterationRecord, User  # noqa: E402
from app.services.iterative_repair_service import (  # noqa: E402
    IterativeRepairService,
)
from app.services.patch_proposal_service import (  # noqa: E402
    PatchProposalService,
)
from extensions import db  # noqa: E402

FILES = {
    "app/__init__.py": "",
    "app/calc.py": "def divide(a, b):\n    return a / b\n",
    "app/other.py": "OTHER = 1\n",
    "tests/test_calc.py": (
        "from app.calc import divide\n\n"
        "def test_divide():\n"
        "    assert divide(1, 0) == 0\n"
    ),
    "tests/test_extra.py": (
        "from app.calc import divide\n\n"
        "def test_positive():\n"
        "    assert divide(4, 2) == 2\n"
    ),
}

ERROR = """Traceback (most recent call last):
  File "C:\\project\\app\\calc.py", line 2, in divide
    return a / b
ZeroDivisionError: division by zero
"""

GOOD = "def divide(a, b):\n    if b == 0:\n        return 0\n    return a / b\n"
BAD = "def divide(a, b):\n    return a + b\n"
BREAKING = "def divide(a, b):\n    return 'x'\n"


def patch_payload(content, path="app/calc.py"):
    return json.dumps({
        "summary": "Repair divide",
        "reasoning": "Guard the divisor.",
        "files": [
            {
                "path": path,
                "operation": "update",
                "content": content,
                "description": "Change the implementation",
            }
        ],
    })


class IterativeRepairTests(unittest.TestCase):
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

    def read_calc(self):
        with open(
            os.path.join(self.root, "app", "calc.py"), encoding="utf-8"
        ) as handle:
            return handle.read()

    def sequence(self, answers):
        answers = list(answers)
        prompts = []

        def generate(prompt):
            prompts.append(prompt)
            return answers.pop(0) if answers else answers

        generate.prompts = prompts
        return generate

    def test_failing_test_triggers_repair_and_feedback_guides_next_attempt(self):
        generate = self.sequence([
            patch_payload(BAD),
            patch_payload(GOOD),
        ])

        result = IterativeRepairService(
            self.root, max_iterations=3
        ).run(
            error_text=ERROR,
            generate_fn=generate,
            test_files=["tests/test_calc.py"],
            approved_scope=["app/calc.py"],
            user_id=self.user.id,
        )

        self.assertEqual(result.status, "repaired", result.reason)
        self.assertEqual(len(result.iterations), 2)
        self.assertEqual(result.iterations[0].status, "failed")
        self.assertEqual(result.iterations[1].status, "passed")
        self.assertIn("still fail", generate.prompts[1])
        self.assertIsNotNone(result.proposal_id)
        self.assertTrue(result.requires_approval)

        # The original files were never modified.
        self.assertIn("return a / b", self.read_calc())

        # Every iteration was persisted.
        rows = RepairIterationRecord.query.order_by(
            RepairIterationRecord.iteration
        ).all()
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0].status, "failed")
        self.assertEqual(rows[1].status, "passed")
        self.assertEqual(rows[0].user_id, self.user.id)

    def test_max_iterations_is_enforced(self):
        result = IterativeRepairService(
            self.root, max_iterations=1
        ).run(
            error_text=ERROR,
            generate_fn=self.sequence([patch_payload(BAD)]),
            test_files=["tests/test_calc.py"],
            approved_scope=["app/calc.py"],
        )
        self.assertEqual(result.status, "max_iterations")
        self.assertEqual(len(result.iterations), 1)

    def test_new_failures_stop_the_loop(self):
        result = IterativeRepairService(
            self.root, max_iterations=3
        ).run(
            error_text=ERROR,
            generate_fn=self.sequence([patch_payload(BREAKING)]),
            test_files=["tests/test_calc.py", "tests/test_extra.py"],
            approved_scope=["app/calc.py"],
        )
        self.assertEqual(result.status, "not_repaired")
        self.assertIn("new failures", result.reason.lower())
        self.assertTrue(result.iterations[0].new_failures)

    def test_cancellation_prevents_further_iterations(self):
        cancel = threading.Event()

        def generate(prompt):
            cancel.set()
            return patch_payload(BAD)

        result = IterativeRepairService(
            self.root, max_iterations=3
        ).run(
            error_text=ERROR,
            generate_fn=generate,
            test_files=["tests/test_calc.py"],
            approved_scope=["app/calc.py"],
            cancel_event=cancel,
        )
        self.assertEqual(result.status, "cancelled")
        self.assertEqual(len(result.iterations), 1)
        self.assertIn("return a / b", self.read_calc())

    def test_regression_is_detected_even_when_target_passes(self):
        # Fixes test_calc (0 == 0) but breaks test_extra (0 != 2).
        result = IterativeRepairService(self.root).run(
            error_text=ERROR,
            generate_fn=self.sequence([
                patch_payload("def divide(a, b):\n    return 0\n")
            ]),
            test_files=["tests/test_calc.py"],
            regression_test_files=["tests/test_extra.py"],
            approved_scope=["app/calc.py"],
        )

        self.assertEqual(result.status, "regression_introduced")
        self.assertEqual(result.iterations[0].status, "regression")
        self.assertIn(
            "tests/test_extra.py::test_positive",
            result.iterations[0].new_failures,
        )
        self.assertIn("not reported as repaired", result.reason)
        self.assertIsNone(result.proposal_id)
        self.assertIn("return a / b", self.read_calc())

    def test_no_regression_when_fix_is_correct(self):
        result = IterativeRepairService(self.root).run(
            error_text=ERROR,
            generate_fn=self.sequence([patch_payload(GOOD)]),
            test_files=["tests/test_calc.py"],
            regression_test_files=["tests/test_extra.py"],
            approved_scope=["app/calc.py"],
        )

        self.assertEqual(result.status, "repaired")
        self.assertEqual(result.iterations[0].status, "passed")

    def test_out_of_scope_patch_is_rejected(self):
        result = IterativeRepairService(self.root).run(
            error_text=ERROR,
            generate_fn=self.sequence([
                patch_payload("OTHER = 2\n", path="app/other.py")
            ]),
            test_files=["tests/test_calc.py"],
            approved_scope=["app/calc.py"],
        )
        self.assertEqual(result.status, "needs_review")
        self.assertEqual(result.iterations[0].status, "out_of_scope")
        self.assertIsNone(result.proposal_id)


if __name__ == "__main__":
    unittest.main()
