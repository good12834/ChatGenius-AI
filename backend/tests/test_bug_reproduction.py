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

from app.services.bug_reproduction_service import (  # noqa: E402
    BugReproductionService,
)
from app.services.root_cause_service import RootCauseAnalyzer  # noqa: E402

FILES = {
    "app/__init__.py": "",
    "app/calc.py": "def divide(a, b):\n    return a / b\n",
    "app/ok.py": "def ok():\n    return True\n",
    "app/other.py": "def thing():\n    return 1\n",
    "app/slow.py": "def slow():\n    return 1\n",
    "app/unique.py": "def unique():\n    return 1\n",
    "tests/test_calc.py": (
        "from app.calc import divide\n\n"
        "def test_divide():\n"
        "    assert divide(1, 0) == 0\n"
    ),
    "tests/test_misc.py": (
        "from app.calc import divide\n\n"
        "def test_misc():\n"
        "    assert divide(4, 2) == 2\n"
    ),
    "tests/test_ok.py": "def test_ok():\n    assert True\n",
    "tests/test_other.py": "def test_other():\n    assert 1 == 2\n",
    "tests/test_slow.py": (
        "import time\n\ndef test_slow():\n    time.sleep(5)\n"
    ),
}

CALC_ERROR = """Traceback (most recent call last):
  File "C:\\project\\app\\calc.py", line 2, in divide
    return a / b
ZeroDivisionError: division by zero
"""

OK_ERROR = """Traceback (most recent call last):
  File "C:\\project\\app\\ok.py", line 2, in ok
    return True
AttributeError: 'bool' object has no attribute 'missing'
"""

OTHER_ERROR = """Traceback (most recent call last):
  File "C:\\project\\app\\other.py", line 2, in thing
    return 1
AttributeError: 'int' object has no attribute 'nope'
"""

SLOW_ERROR = """Traceback (most recent call last):
  File "C:\\project\\app\\slow.py", line 2, in slow
    return 1
TimeoutError: operation timed out
"""

UNIQUE_ERROR = """Traceback (most recent call last):
  File "C:\\project\\app\\unique.py", line 2, in unique
    return 1
ValueError: nothing related
"""


class BugReproductionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp_dir = tempfile.TemporaryDirectory()
        cls.root = cls.temp_dir.name
        for relative, content in FILES.items():
            path = os.path.join(cls.root, relative)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(content)

    @classmethod
    def tearDownClass(cls):
        cls.temp_dir.cleanup()

    def service(self, **kwargs):
        return BugReproductionService(self.root, **kwargs)

    def test_reproduced_with_matching_error(self):
        result = self.service().reproduce(CALC_ERROR)
        payload = result.to_dict()

        self.assertEqual(payload["status"], "reproduced")
        self.assertTrue(payload["original_error_matched"])
        self.assertEqual(payload["execution"]["exit_code"], 1)
        self.assertFalse(payload["execution"]["timed_out"])
        self.assertIn("test_calc", payload["evidence"]["test_file"])
        self.assertIn(
            "ZeroDivisionError", payload["evidence"]["output_excerpt"]
        )
        self.assertTrue(payload["evidence"]["matched_signals"])

    def test_not_reproduced_when_tests_pass(self):
        result = self.service().reproduce(OK_ERROR)
        payload = result.to_dict()

        self.assertEqual(payload["status"], "not_reproduced")
        self.assertEqual(payload["execution"]["exit_code"], 0)
        self.assertFalse(payload["original_error_matched"])

    def test_inconclusive_for_a_different_failure(self):
        result = self.service().reproduce(OTHER_ERROR)
        payload = result.to_dict()

        self.assertEqual(payload["status"], "inconclusive")
        self.assertFalse(payload["original_error_matched"])
        self.assertEqual(payload["execution"]["exit_code"], 1)
        self.assertIn(
            "different reason", payload["reason"].lower()
        )

    def test_timed_out(self):
        result = self.service(timeout=1).reproduce(SLOW_ERROR)
        payload = result.to_dict()

        self.assertEqual(payload["status"], "timed_out")
        self.assertTrue(payload["execution"]["timed_out"])

    def test_no_related_tests(self):
        result = self.service().reproduce(UNIQUE_ERROR)
        payload = result.to_dict()

        self.assertEqual(payload["status"], "inconclusive")
        self.assertIn("no related tests", payload["reason"].lower())
        self.assertIsNone(payload["evidence"]["test_file"])

    def test_discovery_matches_content_and_symbols(self):
        analysis = RootCauseAnalyzer(self.root).analyze(CALC_ERROR)

        # A filename match wins.
        tests = self.service().discover_tests(analysis)
        self.assertIn("tests/test_calc.py", tests)
        self.assertNotIn("tests/test_slow.py", tests)

        # Content/symbol matches are used when no test file name matches.
        from types import SimpleNamespace

        class FakeAnalysis:
            related_files = [{"path": "app/zzz.py"}]
            root_causes = [SimpleNamespace(symbol="divide")]

        content_tests = self.service().discover_tests(FakeAnalysis())
        self.assertIn("tests/test_misc.py", content_tests)

    def test_scenario_is_a_pytest_invocation_not_a_shell(self):
        scenario = self.service().build_scenario(CALC_ERROR)

        self.assertIsInstance(scenario["command"], list)
        self.assertIn("pytest", scenario["command"])
        self.assertIn("tests/test_calc.py", scenario["test_files"])

    def test_reproduction_does_not_modify_the_repository(self):
        before = {}
        for relative in FILES:
            with open(
                os.path.join(self.root, relative), encoding="utf-8"
            ) as handle:
                before[relative] = handle.read()

        self.service().reproduce(CALC_ERROR)

        for relative, content in before.items():
            with open(
                os.path.join(self.root, relative), encoding="utf-8"
            ) as handle:
                self.assertEqual(handle.read(), content, relative)


if __name__ == "__main__":
    unittest.main()
