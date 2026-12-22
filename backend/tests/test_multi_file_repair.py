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

from app.services.multi_file_repair_service import (  # noqa: E402
    MultiFileRepairService,
)

FILES = {
    "app/__init__.py": "",
    "app/calc.py": (
        "from app.helper import clamp\n\n"
        "def divide(a, b):\n"
        "    return a / b\n"
    ),
    "app/helper.py": "def clamp(value):\n    return value\n",
    "app/unrelated.py": "OTHER = 1\n",
    "tests/test_calc.py": (
        "from app.calc import divide\n\n"
        "def test_divide():\n"
        "    assert divide(1, 0) == 0\n"
    ),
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
    "    if b == 0:\n"
    "        return clamp(0)\n"
    "    return a / b\n"
)
FIXED_HELPER = (
    "def clamp(value):\n    if value is None:\n        return 0\n"
    "    return value\n"
)


def patch_payload(files):
    return json.dumps({
        "summary": "Fix divide by zero",
        "reasoning": "Guard the divisor and harden clamp.",
        "files": files,
    })


def file_entry(path, content, operation="update"):
    return {
        "path": path,
        "operation": operation,
        "content": content,
        "description": f"Change {path}",
        "reasoning": "Needed for the fix.",
        "test_changes": "Existing tests cover it.",
        "expected_behavior": "divide(1, 0) == 0",
    }


class MultiFileRepairTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = self.temp_dir.name
        for relative, content in FILES.items():
            path = os.path.join(self.root, relative)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(content)

    def tearDown(self):
        self.temp_dir.cleanup()

    def service(self, timeout=60):
        return MultiFileRepairService(self.root, timeout=timeout)

    def read(self, relative):
        with open(
            os.path.join(self.root, relative), encoding="utf-8"
        ) as handle:
            return handle.read()

    def test_proposes_verified_multifile_repair_without_applying(self):
        def generate(prompt):
            self.assertIn("ZeroDivisionError", prompt)
            self.assertIn("app/calc.py", prompt)
            return patch_payload([
                file_entry("app/calc.py", FIXED_CALC),
                file_entry("app/helper.py", FIXED_HELPER),
            ])

        result = self.service().propose(
            error_text=ERROR, generate_fn=generate
        )
        payload = result.to_dict()

        self.assertEqual(payload["status"], "repaired", payload["reason"])
        self.assertEqual(len(payload["patches"]), 2)
        self.assertIn("a/app/calc.py", payload["diff"])
        self.assertIn("a/app/helper.py", payload["diff"])
        self.assertTrue(payload["validation"]["valid"])
        self.assertTrue(payload["checks"]["success"])
        self.assertEqual(payload["verification"]["status"], "passed")
        self.assertTrue(payload["requires_approval"])

        # Nothing was written to the real repository.
        self.assertIn("return a / b", self.read("app/calc.py"))
        self.assertEqual(
            self.read("app/helper.py"), FILES["app/helper.py"]
        )

    def test_scope_violation_is_flagged(self):
        result = self.service().propose(
            error_text=ERROR,
            generate_fn=lambda prompt: patch_payload([
                file_entry("app/unrelated.py", "OTHER = 2\n")
            ]),
        )
        self.assertEqual(result.status, "needs_review")
        self.assertEqual(result.scope_violations, ["app/unrelated.py"])
        self.assertEqual(result.verification, {})

    def test_invalid_model_output(self):
        result = self.service().propose(
            error_text=ERROR, generate_fn=lambda prompt: "no json"
        )
        self.assertEqual(result.status, "failed")
        self.assertIn("Invalid patch set", result.reason)

    def test_protected_file_is_rejected(self):
        result = self.service().propose(
            error_text=ERROR,
            generate_fn=lambda prompt: patch_payload([
                file_entry(".env", "SECRET=changed\n")
            ]),
        )
        self.assertEqual(result.status, "failed")
        self.assertIn("protected", result.reason.lower())

    def test_not_repaired_when_patch_does_not_fix(self):
        result = self.service().propose(
            error_text=ERROR,
            generate_fn=lambda prompt: patch_payload([
                file_entry(
                    "app/calc.py",
                    "from app.helper import clamp\n\n"
                    "def divide(a, b):\n    return a + b\n",
                )
            ]),
        )
        self.assertEqual(result.status, "not_repaired")
        self.assertEqual(result.verification["status"], "failed")

    def test_max_files_is_enforced(self):
        result = self.service().propose(
            error_text=ERROR,
            max_files=1,
            generate_fn=lambda prompt: patch_payload([
                file_entry("app/calc.py", FIXED_CALC),
                file_entry("app/helper.py", FIXED_HELPER),
            ]),
        )
        self.assertEqual(result.status, "failed")
        self.assertIn("more than 1 files", result.reason)

    def test_generator_exception_is_isolated(self):
        def generate(prompt):
            raise RuntimeError("model down")

        result = self.service().propose(
            error_text=ERROR, generate_fn=generate
        )
        self.assertEqual(result.status, "failed")
        self.assertIn("generator failed", result.reason.lower())

    def test_missing_repository(self):
        result = MultiFileRepairService(None).propose(
            error_text=ERROR, generate_fn=lambda prompt: ""
        )
        self.assertEqual(result.status, "failed")
        self.assertIn("No repository", result.reason)


if __name__ == "__main__":
    unittest.main()
