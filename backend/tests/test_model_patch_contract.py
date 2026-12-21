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

from app.services.model_patch_contract import (  # noqa: E402
    MODEL_PATCH_INSTRUCTIONS,
    PatchSetContractError,
    parse_patch_set,
)


def payload(**overrides):
    data = {
        "summary": "Fix the add function",
        "reasoning": "The tests expect addition.",
        "files": [
            {
                "path": "app/main.py",
                "operation": "update",
                "content": "def add(a, b):\n    return a + b\n",
                "description": "Use addition",
                "reasoning": "The current code subtracts.",
                "test_changes": "Existing test_add now passes.",
                "expected_behavior": "add(2, 3) == 5",
            }
        ],
    }
    data.update(overrides)
    return data


class PatchSetContractTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = self.temp_dir.name
        os.makedirs(os.path.join(self.root, "app"))
        with open(
            os.path.join(self.root, "app", "main.py"), "w", encoding="utf-8"
        ) as handle:
            handle.write("def add(a, b):\n    return a - b\n")

    def tearDown(self):
        self.temp_dir.cleanup()

    def parse(self, data, **kwargs):
        return parse_patch_set(json.dumps(data), **kwargs)

    def test_valid_fenced_patch_set(self):
        text = "```json\n" + json.dumps(payload()) + "\n```"
        patch_set = parse_patch_set(text, repository_root=self.root)

        self.assertEqual(patch_set.summary, "Fix the add function")
        self.assertEqual(len(patch_set.files), 1)
        self.assertEqual(
            patch_set.files[0].operation, "update"
        )
        self.assertEqual(
            patch_set.files[0].expected_behavior, "add(2, 3) == 5"
        )
        self.assertEqual(
            patch_set.to_patches()[0]["path"], "app/main.py"
        )
        self.assertEqual(
            patch_set.to_dict()["files"][0]["content_chars"], 32
        )

    def test_contract_errors(self):
        cases = [
            "not json at all",
            json.dumps({"files": payload()["files"]}),
            json.dumps(payload(files=[])),
            json.dumps(payload(files=[{"path": "app/main.py"}])),
            json.dumps(payload(files=[
                {
                    "path": "app/main.py",
                    "operation": "rename",
                    "content": "x",
                    "description": "d",
                }
            ])),
        ]
        for raw in cases:
            with self.assertRaises(PatchSetContractError, msg=raw):
                parse_patch_set(raw)

        with self.assertRaises(PatchSetContractError):
            parse_patch_set("")

    def test_unsafe_or_protected_paths_are_rejected_by_the_engine(self):
        for bad_path in ("../escape.py", ".env"):
            with self.assertRaises(PatchSetContractError):
                self.parse(
                    payload(files=[
                        {
                            "path": bad_path,
                            "operation": "update",
                            "content": "X = 1\n",
                            "description": "bad",
                        }
                    ]),
                    repository_root=self.root,
                )

    def test_duplicate_paths_are_rejected(self):
        file_entry = payload()["files"][0]
        with self.assertRaises(PatchSetContractError):
            self.parse(payload(files=[file_entry, file_entry]))

    def test_delete_has_no_content_requirement(self):
        patch_set = self.parse(payload(files=[
            {
                "path": "app/main.py",
                "operation": "delete",
                "description": "Remove the module",
            }
        ]))
        self.assertIsNone(patch_set.files[0].content)
        self.assertNotIn("content", patch_set.to_patches()[0])

    def test_instructions_describe_the_contract(self):
        for field in (
            "summary",
            "files",
            "description",
            "reasoning",
            "test_changes",
            "expected_behavior",
        ):
            self.assertIn(field, MODEL_PATCH_INSTRUCTIONS)


if __name__ == "__main__":
    unittest.main()
