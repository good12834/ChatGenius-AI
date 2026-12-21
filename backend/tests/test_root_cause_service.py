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

from app.services.root_cause_service import (  # noqa: E402
    RootCauseAnalyzer,
)

FILES = {
    "app/__init__.py": "",
    "app/routes.py": (
        "from app.service import run\n\n"
        "def handle():\n"
        "    return run(5)\n"
    ),
    "app/service.py": (
        "from app.helper import helper\n\n"
        "def run(value):\n"
        "    return helper(value)\n"
    ),
    "app/helper.py": (
        "def helper(value):\n"
        "    return value.missing_attribute\n"
    ),
    "app/web.py": (
        "import requests_toolbelt\n\n"
        "def fetch():\n"
        "    return requests_toolbelt.get()\n"
    ),
}

ATTRIBUTE_TRACEBACK = """Traceback (most recent call last):
  File "C:\\project\\app\\routes.py", line 4, in handle
    return run(5)
  File "C:\\project\\app\\service.py", line 4, in run
    return helper(value)
  File "C:\\project\\app\\helper.py", line 2, in helper
    return value.missing_attribute
AttributeError: 'int' object has no attribute 'missing_attribute'
"""

MISSING_MODULE = """Traceback (most recent call last):
  File "C:\\project\\app\\web.py", line 4, in fetch
    return requests_toolbelt.get()
ModuleNotFoundError: No module named 'requests_toolbelt'
"""


class RootCauseAnalyzerTests(unittest.TestCase):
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

    def analyzer(self):
        return RootCauseAnalyzer(self.root)

    def test_attribute_error_correlates_repository_frames(self):
        analysis = self.analyzer().analyze(ATTRIBUTE_TRACEBACK)
        payload = analysis.to_dict()

        self.assertEqual(payload["error_type"], "AttributeError")
        self.assertEqual(payload["framework"], "Python")
        self.assertEqual(payload["category"], "attribute_error")
        self.assertIn(payload["severity"], ("medium", "high"))

        files = [item["file"] for item in payload["root_causes"]]
        self.assertIn("app/service.py", files)
        self.assertIn("app/helper.py", files)

        top = payload["root_causes"][0]
        self.assertGreaterEqual(top["confidence"], 0.55)
        self.assertIn(top["status"], ("likely", "confirmed"))
        self.assertTrue(
            any("defined at line" in item for item in top["evidence"])
        )

        related = [item["path"] for item in payload["related_files"]]
        self.assertIn("app/service.py", related)
        self.assertIn("app/routes.py", related)

        self.assertIn("Inspect", payload["recommended_next_step"])

    def test_missing_module_is_confirmed_by_imports(self):
        analysis = self.analyzer().analyze(MISSING_MODULE)
        payload = analysis.to_dict()

        self.assertEqual(payload["category"], "import_error")
        self.assertEqual(payload["severity"], "high")

        top = payload["root_causes"][0]
        self.assertEqual(top["status"], "confirmed")
        self.assertGreaterEqual(top["confidence"], 0.85)
        self.assertIn("requests_toolbelt", top["description"])
        self.assertEqual(top["file"], "app/web.py")
        self.assertTrue(
            any("import" in item.lower() for item in top["evidence"])
        )

    def test_without_repository_is_still_structured(self):
        analysis = RootCauseAnalyzer().analyze(ATTRIBUTE_TRACEBACK)
        payload = analysis.to_dict()

        self.assertFalse(payload["metadata"]["repository_indexed"])
        self.assertTrue(payload["root_causes"])
        self.assertTrue(
            all(
                item["status"] == "speculative"
                for item in payload["root_causes"]
            )
        )
        json.dumps(payload)  # JSON-safe

    def test_classification(self):
        syntax = self.analyzer().analyze(
            'File "app/broken.py", line 3\n    def broken(:\n'
            "SyntaxError: invalid syntax"
        ).to_dict()
        self.assertEqual(syntax["category"], "syntax_error")
        self.assertEqual(syntax["severity"], "high")

        timeout = self.analyzer().analyze(
            "requests.exceptions.ReadTimeout: HTTPSConnectionPool: "
            "Read timed out after 10 seconds"
        ).to_dict()
        self.assertEqual(timeout["category"], "timeout")
        self.assertEqual(timeout["severity"], "medium")

        js = self.analyzer().analyze(
            "TypeError: x is undefined\n"
            "    at App (http://localhost:5173/src/App.jsx:3:2)"
        ).to_dict()
        self.assertEqual(js["framework"], "JavaScript")
        self.assertEqual(js["category"], "type_error")

    def test_analysis_is_read_only(self):
        before = {}
        for relative in FILES:
            with open(
                os.path.join(self.root, relative), encoding="utf-8"
            ) as handle:
                before[relative] = handle.read()

        self.analyzer().analyze(ATTRIBUTE_TRACEBACK)
        self.analyzer().analyze(MISSING_MODULE)

        for relative, content in before.items():
            with open(
                os.path.join(self.root, relative), encoding="utf-8"
            ) as handle:
                self.assertEqual(handle.read(), content, relative)

    def test_hypotheses_are_ranked_and_bounded(self):
        analysis = self.analyzer().analyze(ATTRIBUTE_TRACEBACK)
        confidences = [item.confidence for item in analysis.root_causes]
        self.assertEqual(confidences, sorted(confidences, reverse=True))
        self.assertLessEqual(len(analysis.root_causes), 6)
        self.assertEqual(
            analysis.metadata["hypothesis_count"],
            len(analysis.root_causes),
        )


if __name__ == "__main__":
    unittest.main()
