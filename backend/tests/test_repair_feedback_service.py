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

from app.services.repair_feedback_service import (  # noqa: E402
    RepairFeedbackService,
)

BASELINE = ["tests/test_calc.py::test_divide"]


class RepairFeedbackTests(unittest.TestCase):
    def test_passed_run(self):
        feedback = RepairFeedbackService.analyze(
            {"status": "passed", "exit_code": 0, "output_excerpt": "1 passed"}
        )
        self.assertEqual(feedback.status, "passed")
        self.assertIn("pass", feedback.prompt_hint.lower())

    def test_failed_run_distinguishes_original_failures(self):
        output = (
            "FAILED tests/test_calc.py::test_divide - AssertionError\n"
            "1 failed"
        )
        feedback = RepairFeedbackService.analyze(
            {"status": "failed", "exit_code": 1, "output_excerpt": output},
            baseline_failures=BASELINE,
        )
        self.assertEqual(feedback.status, "failed")
        self.assertEqual(feedback.new_failures, [])
        self.assertEqual(
            feedback.original_failures, BASELINE
        )
        self.assertIn("still fail", feedback.prompt_hint)

    def test_new_failure_is_flagged(self):
        output = (
            "FAILED tests/test_extra.py::test_positive - AssertionError\n"
            "FAILED tests/test_calc.py::test_divide - AssertionError\n"
        )
        feedback = RepairFeedbackService.analyze(
            {"status": "failed", "exit_code": 1, "output_excerpt": output},
            baseline_failures=BASELINE,
        )
        self.assertEqual(
            feedback.new_failures, ["tests/test_extra.py::test_positive"]
        )
        self.assertIn("introduced new failures", feedback.prompt_hint)
        self.assertIn("test_positive", feedback.prompt_hint)

    def test_timeout_and_error_classification(self):
        timeout = RepairFeedbackService.analyze(
            {"timed_out": True, "exit_code": None}
        )
        self.assertEqual(timeout.status, "timed_out")
        self.assertIn("timed out", timeout.prompt_hint.lower())

        error = RepairFeedbackService.analyze(
            {"exit_code": None, "output_excerpt": ""}
        )
        self.assertEqual(error.status, "error")

    def test_resolved_tests_and_explicit_failed_tests(self):
        feedback = RepairFeedbackService.analyze(
            {
                "status": "failed",
                "exit_code": 1,
                "failed_tests": ["tests/test_new.py::test_new"],
                "output_excerpt": "no markers here",
            },
            baseline_failures=BASELINE,
        )
        self.assertEqual(
            feedback.failing_tests, ["tests/test_new.py::test_new"]
        )
        self.assertEqual(feedback.resolved_tests, BASELINE)


if __name__ == "__main__":
    unittest.main()
