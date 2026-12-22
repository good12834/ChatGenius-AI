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

from app.services.dependency_repair_service import (  # noqa: E402
    DependencyRepairService,
)
from app.services.multi_file_repair_service import (  # noqa: E402
    MultiFileRepairService,
)

FILES = {
    "app/__init__.py": "",
    "app/utils.py": "def helper(value):\n    return value\n",
    "app/service.py": (
        "from app.utils import helper\n\n"
        "def run(value):\n"
        "    return helper(value)\n"
    ),
    "app/unrelated.py": "X = 1\n",
}


def patch(path, content, operation="update"):
    return {"path": path, "operation": operation, "content": content}


def patch_payload(files):
    return json.dumps({
        "summary": "Coordinated repair",
        "files": [
            {
                "path": item["path"],
                "operation": item["operation"],
                "content": item["content"],
                "description": f"Change {item['path']}",
            }
            for item in files
        ],
    })


class DependencyRepairTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = self.temp_dir.name
        for relative, content in FILES.items():
            path = os.path.join(self.root, relative)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(content)
        self.service = DependencyRepairService(self.root)

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_graph_analysis_and_related_files(self):
        graph = self.service.analyze()

        self.assertIn("app/utils.py", graph.imports["app/service.py"])
        self.assertIn("app/service.py", graph.imported_by["app/utils.py"])
        self.assertIn("helper", graph.symbols["app/utils.py"])
        self.assertIn(
            ["app.utils", "helper"],
            graph.imported_symbols["app/service.py"],
        )
        self.assertEqual(
            graph.related("app/utils.py"), ["app/service.py"]
        )

    def test_consistent_patch(self):
        outcome = self.service.validate_coordination([
            patch(
                "app/utils.py",
                "def helper(value):\n    return value * 2\n",
            )
        ])
        self.assertTrue(outcome["consistent"], outcome["issues"])
        self.assertEqual(outcome["issues"], [])

    def test_uncoordinated_rename_is_detected(self):
        outcome = self.service.validate_coordination([
            patch(
                "app/utils.py",
                "def assist(value):\n    return value\n",
            )
        ])
        self.assertFalse(outcome["consistent"])
        self.assertTrue(
            any(
                "app/service.py" in issue and "helper" in issue
                for issue in outcome["issues"]
            )
        )
        self.assertIn("app/service.py", outcome["suggested_files"])

    def test_coordinated_rename_is_consistent(self):
        outcome = self.service.validate_coordination([
            patch(
                "app/utils.py",
                "def assist(value):\n    return value\n",
            ),
            patch(
                "app/service.py",
                "from app.utils import assist\n\n"
                "def run(value):\n"
                "    return assist(value)\n",
            ),
        ])
        self.assertTrue(outcome["consistent"], outcome["issues"])

    def test_dangling_import_is_detected(self):
        outcome = self.service.validate_coordination([
            patch(
                "app/service.py",
                "from app.utils import missing\n\n"
                "def run(value):\n"
                "    return missing(value)\n",
            )
        ])
        self.assertFalse(outcome["consistent"])
        self.assertTrue(
            any("missing" in issue for issue in outcome["issues"])
        )

    def test_delete_without_dependent_update_is_detected(self):
        outcome = self.service.validate_coordination([
            patch("app/utils.py", None, operation="delete")
        ])
        self.assertFalse(outcome["consistent"])
        self.assertTrue(
            any(
                "deletes" in issue or "no longer defines" in issue
                for issue in outcome["issues"]
            )
        )

    def test_plan_scope_includes_dependencies(self):
        outcome = self.service.plan_scope(
            "Traceback (most recent call last):\n"
            '  File "C:\\project\\app\\service.py", line 5, in run\n'
            "    return helper(value)\n"
            "TypeError: 'int' object is not callable\n"
        )
        self.assertIn("app/service.py", outcome["scope"])
        self.assertIn("app/utils.py", outcome["scope"])
        self.assertIn("app/utils.py", outcome["rationale"])

    def test_multi_file_repair_flags_uncoordinated_patch(self):
        error = (
            "Traceback (most recent call last):\n"
            '  File "C:\\project\\app\\utils.py", line 2, in helper\n'
            "    return value\n"
            "TypeError: bad value\n"
        )
        result = MultiFileRepairService(self.root).propose(
            error_text=error,
            generate_fn=lambda prompt: patch_payload([
                patch(
                    "app/utils.py",
                    "def assist(value):\n    return value\n",
                )
            ]),
        )
        self.assertEqual(result.status, "needs_review")
        self.assertFalse(result.coordination["consistent"])
        self.assertIn("not coordinated", result.reason)


if __name__ == "__main__":
    unittest.main()
