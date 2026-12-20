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

from app.services.patch_engine import (  # noqa: E402
    FilePatch,
    PatchEngine,
    PatchError,
)

FILES = {
    "app/__init__.py": "",
    "app/main.py": "def add(a, b):\n    return a - b\n",
    "app/utils.py": "def helper():\n    return 1\n",
    "tests/test_main.py": (
        "from app.main import add\n\n"
        "def test_add():\n"
        "    assert add(2, 3) == 5\n"
    ),
    ".env": "SECRET=abc\n",
}


class PatchEngineTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = self.temp_dir.name
        for relative, content in FILES.items():
            path = os.path.join(self.root, relative)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(content)
        self.engine = PatchEngine(self.root)

    def tearDown(self):
        self.temp_dir.cleanup()

    def patch(self, **overrides):
        data = {
            "path": "app/main.py",
            "operation": "update",
            "content": "def add(a, b):\n    return a + b\n",
        }
        data.update(overrides)
        return data

    def test_validation_rejects_unsafe_patches(self):
        cases = [
            [],
            [self.patch(path=".env")],
            [self.patch(path="../escape.py")],
            [self.patch(path="app/data.bin")],
            [self.patch(operation="create")],
            [self.patch(path="app/missing.py")],
            [self.patch(content=None)],
            [self.patch(), self.patch()],
        ]
        for patches in cases:
            validation = self.engine.validate(patches)
            self.assertFalse(validation.is_valid, patches)

        validation = self.engine.validate([self.patch()])
        self.assertTrue(validation.is_valid)
        self.assertEqual(len(validation.patches), 1)

    def test_hash_conflict_detection(self):
        conflict = self.engine.validate([
            self.patch(expected_sha256="0" * 64)
        ])
        self.assertFalse(conflict.is_valid)
        self.assertIn("hash mismatch", conflict.errors[0])

        import hashlib

        with open(
            os.path.join(self.root, "app", "main.py"), "rb"
        ) as handle:
            digest = hashlib.sha256(handle.read()).hexdigest()

        ok = self.engine.validate([self.patch(expected_sha256=digest)])
        self.assertTrue(ok.is_valid)

    def test_git_style_diff(self):
        diff = self.engine.diff(FilePatch.from_dict(self.patch()))

        self.assertIn("--- a/app/main.py", diff)
        self.assertIn("+++ b/app/main.py", diff)
        self.assertIn("-    return a - b", diff)
        self.assertIn("+    return a + b", diff)

    def test_workspace_is_isolated_from_the_repository(self):
        patches = [
            FilePatch.from_dict(self.patch()),
            FilePatch.from_dict({
                "path": "app/new_module.py",
                "operation": "create",
                "content": "VALUE = 2\n",
            }),
        ]

        outcome = self.engine.apply_to_workspace(patches)
        workspace = outcome["workspace"]
        try:
            with open(
                os.path.join(workspace, "app", "main.py"),
                encoding="utf-8",
            ) as handle:
                self.assertIn("a + b", handle.read())
            self.assertTrue(
                os.path.isfile(
                    os.path.join(workspace, "app", "new_module.py")
                )
            )

            # The real repository is untouched.
            with open(
                os.path.join(self.root, "app", "main.py"),
                encoding="utf-8",
            ) as handle:
                self.assertIn("a - b", handle.read())
            self.assertFalse(
                os.path.isfile(os.path.join(self.root, "app", "new_module.py"))
            )

            checks = self.engine.run_checks(workspace)
            self.assertTrue(checks["success"], checks)
            self.assertTrue(checks["tests"]["success"])

            failing = self.engine.apply_to_workspace([
                FilePatch.from_dict(self.patch(
                    content="def add(a, b):\n    return a * b\n"
                ))
            ])
            failing_checks = self.engine.run_checks(failing["workspace"])
            self.assertFalse(failing_checks["success"])
            self.assertFalse(failing_checks["tests"]["success"])

            broken = self.engine.apply_to_workspace([
                FilePatch.from_dict(self.patch(
                    path="app/utils.py",
                    content="def helper(:\n",
                ))
            ])
            broken_checks = self.engine.run_checks(broken["workspace"])
            self.assertFalse(broken_checks["success"])
            self.assertTrue(broken_checks["compile_failures"])
        finally:
            import shutil

            shutil.rmtree(workspace, ignore_errors=True)
            shutil.rmtree(failing["workspace"], ignore_errors=True)
            shutil.rmtree(broken["workspace"], ignore_errors=True)

    def test_apply_requires_approval(self):
        patches = [FilePatch.from_dict(self.patch())]

        with self.assertRaises(PatchError):
            self.engine.apply(patches)

        with open(
            os.path.join(self.root, "app", "main.py"), encoding="utf-8"
        ) as handle:
            self.assertIn("a - b", handle.read())

    def test_apply_and_rollback(self):
        patches = [
            FilePatch.from_dict(self.patch()),
            FilePatch.from_dict({
                "path": "app/created.py",
                "operation": "create",
                "content": "NEW = True\n",
            }),
        ]

        application = self.engine.apply(patches, approved=True)

        with open(
            os.path.join(self.root, "app", "main.py"), encoding="utf-8"
        ) as handle:
            self.assertIn("a + b", handle.read())
        self.assertTrue(
            os.path.isfile(os.path.join(self.root, "app", "created.py"))
        )

        restored = self.engine.rollback(application)

        self.assertGreaterEqual(restored, 2)
        with open(
            os.path.join(self.root, "app", "main.py"), encoding="utf-8"
        ) as handle:
            self.assertIn("a - b", handle.read())
        self.assertFalse(
            os.path.isfile(os.path.join(self.root, "app", "created.py"))
        )

    def test_apply_rejects_invalid_sets(self):
        with self.assertRaises(PatchError):
            self.engine.apply(
                [FilePatch.from_dict(self.patch(path=".env"))],
                approved=True,
            )


if __name__ == "__main__":
    unittest.main()
