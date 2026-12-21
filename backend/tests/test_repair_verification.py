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
    DebuggingPlan,
    DebuggingPlanGenerator,
    FixStrategy,
)
from app.services.repair_verification_service import (  # noqa: E402
    RepairVerificationService,
)
from extensions import db  # noqa: E402

FILES = {
    "app/__init__.py": "",
    "app/calc.py": "def divide(a, b):\n    return a / b\n",
    "tests/test_calc.py": (
        "from app.calc import divide\n\n"
        "def test_divide():\n"
        "    assert divide(1, 0) == 0\n"
    ),
    "tests/test_other.py": "def test_other():\n    assert 1 == 2\n",
    "tests/test_ok.py": "def test_ok():\n    assert True\n",
}

FIXED_CALC = (
    "def divide(a, b):\n    if b == 0:\n        return 0\n    return a / b\n"
)

ERROR = """Traceback (most recent call last):
  File "C:\\project\\app\\calc.py", line 2, in divide
    return a / b
ZeroDivisionError: division by zero
"""


class RepairVerificationTests(unittest.TestCase):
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

    def service(self, timeout=60):
        return RepairVerificationService(self.root, timeout=timeout)

    def test_passed_when_targeted_tests_pass(self):
        result = self.service().verify(
            error_text=ERROR,
            test_files=["tests/test_calc.py"],
            patched_files={"app/calc.py": FIXED_CALC},
            expected_fix_markers=["if b == 0"],
        )
        payload = result.to_dict()

        self.assertEqual(payload["status"], "passed")
        self.assertEqual(payload["targeted"]["status"], "passed")
        self.assertTrue(payload["original_error_in_baseline"])
        self.assertFalse(payload["original_error_after"])
        self.assertTrue(payload["patch_verified"])
        self.assertEqual(payload["new_failures"], [])
        self.assertIn("tests/test_calc.py::test_divide", payload["fixed_tests"])

        execution = payload["targeted"]
        for key in ("exit_code", "duration_ms", "timed_out", "output_excerpt"):
            self.assertIn(key, execution)

    def test_partial_when_preexisting_failures_remain(self):
        result = self.service().verify(
            error_text=ERROR,
            test_files=["tests/test_calc.py"],
            patched_files={"app/calc.py": FIXED_CALC},
            include_full_suite=True,
        )
        payload = result.to_dict()

        self.assertEqual(payload["status"], "partial")
        self.assertEqual(payload["new_failures"], [])
        self.assertIn(
            "tests/test_other.py::test_other",
            payload["preexisting_failures"],
        )
        self.assertEqual(payload["regression"]["status"], "failed")

    def test_failed_when_targeted_tests_still_fail(self):
        result = self.service().verify(
            error_text=ERROR,
            test_files=["tests/test_calc.py"],
            patched_files={
                "app/calc.py": "def divide(a, b):\n    return a + b\n"
            },
        )

        self.assertEqual(result.status, "failed")
        self.assertIn("targeted", result.reason.lower())

    def test_new_regression_is_detected(self):
        result = self.service().verify(
            error_text=ERROR,
            test_files=["tests/test_calc.py", "tests/test_ok.py"],
            patched_files={
                "app/calc.py": FIXED_CALC,
                "tests/test_ok.py": "def test_ok():\n    assert False\n",
            },
            include_full_suite=True,
        )

        self.assertEqual(result.status, "failed")
        self.assertIn("tests/test_ok.py::test_ok", result.new_failures)

    def test_timeout_is_inconclusive(self):
        slow = os.path.join(self.root, "tests", "test_slow.py")
        with open(slow, "w", encoding="utf-8") as handle:
            handle.write(
                "import time\n\ndef test_slow():\n    time.sleep(4)\n"
            )
        try:
            result = self.service(timeout=1).verify(
                error_text=ERROR,
                test_files=["tests/test_slow.py"],
                patched_files={},
            )
        finally:
            os.remove(slow)

        self.assertEqual(result.status, "inconclusive")
        self.assertTrue(result.targeted.timed_out)

    def test_not_run_without_tests(self):
        result = self.service().verify(
            error_text=ERROR,
            test_files=[],
            patched_files={},
        )
        self.assertEqual(result.status, "not_run")
        self.assertIsNone(result.targeted)

    def test_unverified_fix_is_inconclusive(self):
        result = self.service().verify(
            error_text=ERROR,
            test_files=["tests/test_calc.py"],
            patched_files={"app/calc.py": FIXED_CALC},
            expected_fix_markers=["this marker is absent"],
        )
        self.assertFalse(result.patch_verified)
        self.assertEqual(result.status, "inconclusive")

    def test_persistence_and_ownership(self):
        plan = DebuggingPlan(
            status="ready_for_review",
            error_type="ZeroDivisionError",
            root_cause_id="rc_1",
            strategies=[
                FixStrategy(
                    title="Fix calc",
                    affected_files=["app/calc.py"],
                )
            ],
        )
        plan_id = DebuggingPlanGenerator.persist(
            plan, user_id=self.user.id
        )

        result = self.service().verify(
            error_text=ERROR,
            test_files=["tests/test_calc.py"],
            patched_files={"app/calc.py": FIXED_CALC},
            plan_id=plan_id,
            proposal_id="pp_example",
            approval_user_id=self.user.id,
            execution_status="success",
        )

        self.assertTrue(
            RepairVerificationService.persist(
                result, plan_id=plan_id, user_id=self.user.id
            )
        )
        loaded = RepairVerificationService.load(plan_id, self.user.id)
        self.assertEqual(loaded["status"], "passed")
        self.assertEqual(loaded["proposal_id"], "pp_example")
        self.assertEqual(loaded["execution_status"], "success")
        self.assertIsNone(
            RepairVerificationService.load(plan_id, self.other.id)
        )


if __name__ == "__main__":
    unittest.main()
