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

from app.services.repository_service import (  # noqa: E402
    RepositoryError,
    RepositoryService,
)

FILES = {
    "app/__init__.py": "",
    "app/auth.py": (
        "from app.models import User\n"
        "from .utils import hash_password\n\n"
        "def login(email, password):\n"
        "    return User.query.filter_by(email=email).first()\n"
    ),
    "app/models.py": "class User:\n    pass\n",
    "app/utils.py": "def hash_password(value):\n    return value\n",
    "frontend/App.jsx": (
        'import { login } from "../services/authApi";\n'
        "export default function App() { return login; }\n"
    ),
    "frontend/services/authApi.js": (
        'export const login = (data) => fetch("/auth/login", data);\n'
    ),
    "node_modules/ignored/index.js": "module.exports = 1;\n",
    ".git/config": "[core]\n",
    ".env": "SECRET=abc\n",
    "secrets/key.pem": "private\n",
    "README.md": "# Project\n",
    "big.bin": "binary",
}


class RepositoryServiceTests(unittest.TestCase):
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
        service = RepositoryService(self.root, **kwargs)
        service.index()
        return service

    def test_root_validation(self):
        with self.assertRaises(RepositoryError):
            RepositoryService("")
        with self.assertRaises(RepositoryError):
            RepositoryService(os.path.join(self.root, "missing"))

    def test_indexing_respects_boundaries(self):
        service = self.service()
        paths = set(service.files)

        self.assertIn("app/auth.py", paths)
        self.assertIn("frontend/App.jsx", paths)
        self.assertIn("README.md", paths)

        self.assertNotIn("node_modules/ignored/index.js", paths)
        self.assertNotIn(".git/config", paths)
        self.assertNotIn(".env", paths)
        self.assertNotIn("secrets/key.pem", paths)
        self.assertNotIn("big.bin", paths)

    def test_import_analysis_and_dependents(self):
        service = self.service()

        auth = service.files["app/auth.py"]
        self.assertIn("app.models", auth.imports)
        self.assertIn("utils", auth.imports)

        utils = service.files["app/utils.py"]
        self.assertIn("app/auth.py", utils.imported_by)

        api = service.files["frontend/services/authApi.js"]
        self.assertEqual(api.imports, [])
        app_jsx = service.files["frontend/App.jsx"]
        self.assertIn("../services/authApi", app_jsx.imports)
        self.assertIn("frontend/App.jsx", api.imported_by)

    def test_max_files_cap(self):
        service = self.service(max_files=2)
        self.assertEqual(len(service.files), 2)

    def test_relevant_file_selection(self):
        service = self.service()

        selected = service.select("auth login")
        paths = [item["path"] for item in selected]
        self.assertIn("app/auth.py", paths)
        auth = next(item for item in selected if item["path"] == "app/auth.py")
        self.assertGreater(auth["score"], 0)
        self.assertTrue(auth["reasons"])
        self.assertTrue(auth["modifiable"])

        selected = service.select("utils")
        paths = [item["path"] for item in selected]
        self.assertIn("app/utils.py", paths)
        self.assertIn("app/auth.py", paths)

        self.assertEqual(service.select(""), [])
        self.assertEqual(service.select("zzznothing"), [])

    def test_safe_reading(self):
        service = self.service()

        content = service.read_file("app/auth.py")
        self.assertIn("def login", content)

        outside = os.path.join(self.root, "..", "outside.txt")
        with open(outside, "w", encoding="utf-8") as handle:
            handle.write("outside")
        try:
            with self.assertRaises(RepositoryError):
                service.read_file("../outside.txt")
        finally:
            os.remove(outside)

        for bad in ("big.bin", os.path.join(self.root, "app", "auth.py")):
            with self.assertRaises(RepositoryError, msg=bad):
                service.read_file(bad)

    def test_modification_boundaries(self):
        service = self.service()

        self.assertTrue(service.can_modify("app/auth.py"))
        self.assertFalse(service.can_modify(".env"))
        self.assertFalse(service.can_modify("secrets/key.pem"))
        self.assertFalse(service.can_modify("../outside.py"))

    def test_cross_file_context_is_bounded(self):
        service = self.service()

        context = service.build_context(
            ["app/auth.py", "app/models.py"],
            char_limit=400,
            per_file_chars=40,
        )
        self.assertIn("=== FILE: app/auth.py ===", context)
        self.assertLessEqual(len(context), 450)
        self.assertIn("truncated", context.lower())


if __name__ == "__main__":
    unittest.main()
