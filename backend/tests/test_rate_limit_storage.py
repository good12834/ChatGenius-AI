import os
import sys
import tempfile
import time
import unittest
import warnings
from unittest.mock import patch

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from config import Config  # noqa: E402

Config.SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
Config.JWT_SECRET_KEY = "test-jwt-secret-key-for-unit-tests"
Config.SECRET_KEY = "test-secret-key"

import extensions  # noqa: E402
from app import create_app  # noqa: E402
from rate_limit_storage import SQLAlchemyStorage  # noqa: E402


class RateLimitStorageTestCase(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            self.app = create_app()
        self.creation_warnings = [str(item.message) for item in caught]
        self.app.config.update(
            TESTING=True,
            SQLALCHEMY_DATABASE_URI="sqlite:///:memory:",
            JWT_SECRET_KEY="test-jwt-secret-key-for-unit-tests",
            SECRET_KEY="test-secret-key",
            UPLOAD_FOLDER=self.temp_dir.name,
            GEMINI_ENABLED=False,
            OLLAMA_ENABLED=True,
        )
        self.ctx = self.app.app_context()
        self.ctx.push()
        self.client = self.app.test_client()
        self.storage = extensions.limiter._storage

    def tearDown(self):
        extensions.limiter.reset()
        self.ctx.pop()
        self.temp_dir.cleanup()

    def test_no_in_memory_storage_warning_and_sqlalchemy_backend(self):
        self.assertFalse(
            any("in-memory storage" in message for message in self.creation_warnings),
            self.creation_warnings,
        )
        self.assertIsInstance(self.storage, SQLAlchemyStorage)

    def test_storage_url_resolution(self):
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("RATE_LIMIT_STORAGE_URL", None)
            self.assertEqual(
                extensions._resolve_rate_limit_storage(),
                ("sqlalchemy://", {}),
            )
        with patch.dict(
            os.environ,
            {"RATE_LIMIT_STORAGE_URL": "redis://localhost:6379/0"},
        ):
            self.assertEqual(
                extensions._resolve_rate_limit_storage(),
                ("redis://localhost:6379/0", {}),
            )
        db_url = "mysql+pymysql://user:pass@localhost/chatgenius_ai"
        with patch.dict(os.environ, {"RATE_LIMIT_STORAGE_URL": db_url}):
            self.assertEqual(
                extensions._resolve_rate_limit_storage(),
                ("sqlalchemy://", {"database_uri": db_url}),
            )

    def test_incr_get_expiry_clear_and_reset(self):
        self.storage.clear("unit-key")
        self.assertEqual(self.storage.get("unit-key"), 0)
        self.assertEqual(self.storage.incr("unit-key", 60, 1), 1)
        self.assertEqual(self.storage.incr("unit-key", 60, 2), 3)
        self.assertEqual(self.storage.get("unit-key"), 3)
        self.assertGreater(self.storage.get_expiry("unit-key"), time.time())
        self.assertTrue(self.storage.check())

        self.storage.clear("unit-key")
        self.assertEqual(self.storage.get("unit-key"), 0)

        self.storage.incr("unit-a", 60)
        self.storage.incr("unit-b", 60)
        self.assertGreaterEqual(self.storage.reset(), 2)
        self.assertEqual(self.storage.get("unit-a"), 0)
        self.assertEqual(self.storage.get("unit-b"), 0)

    def test_expired_counter_starts_new_window(self):
        self.assertEqual(self.storage.incr("expired-key", -1, 4), 4)
        self.assertEqual(self.storage.get("expired-key"), 0)
        self.assertLessEqual(self.storage.get_expiry("expired-key"), time.time())
        self.assertEqual(self.storage.incr("expired-key", 60, 2), 2)
        self.assertEqual(self.storage.get("expired-key"), 2)

    def test_standalone_database_uri(self):
        database = os.path.join(self.temp_dir.name, "limits.sqlite")
        storage = SQLAlchemyStorage(database_uri=f"sqlite:///{database}")
        try:
            self.assertEqual(storage.incr("standalone", 60), 1)
            self.assertEqual(storage.incr("standalone", 60), 2)
            self.assertEqual(storage.get("standalone"), 2)
        finally:
            storage.close()

    def test_login_rate_limit_uses_persistent_storage(self):
        payload = {"email": "", "password": ""}
        for _ in range(5):
            response = self.client.post("/api/auth/login", json=payload)
            self.assertEqual(response.status_code, 400)
        response = self.client.post("/api/auth/login", json=payload)
        self.assertEqual(response.status_code, 429)

        extensions.limiter.reset()
        response = self.client.post("/api/auth/login", json=payload)
        self.assertEqual(response.status_code, 400)


if __name__ == "__main__":
    unittest.main()
