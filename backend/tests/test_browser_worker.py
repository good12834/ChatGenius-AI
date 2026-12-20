import os
import sys
import unittest
from unittest.mock import patch

import requests as requests_module
from flask_jwt_extended import create_access_token

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from config import Config  # noqa: E402

Config.SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
Config.JWT_SECRET_KEY = "test-jwt-secret-key-for-unit-tests"
Config.SECRET_KEY = "test-secret-key"

from app import create_app  # noqa: E402
from app.models import User  # noqa: E402
from app.services.browser.driver import (  # noqa: E402
    BrowserActionUnsupported,
    BrowserDriver,
    PageSnapshot,
)
from app.services.browser.remote_driver import RemoteBrowserDriver  # noqa: E402
from app.services.browser.session_manager import (  # noqa: E402
    BrowserSessionManager,
)
from app.services.browser_service import BrowserError  # noqa: E402
from browser_worker.app import create_worker_app  # noqa: E402
from extensions import db  # noqa: E402


class WorkerFakeDriver(BrowserDriver):
    name = "fake"

    def __init__(self):
        self.closed = False

    def open(self, url):
        return PageSnapshot(
            url=url, title="Page", text="hello", driver=self.name
        )

    def inspect(self):
        return PageSnapshot(title="Page", text="hello", driver=self.name)

    def close(self):
        self.closed = True


class FakeHttpResponse:
    def __init__(self, status_code=200, body=None):
        self.status_code = status_code
        self._body = body or {}

    def json(self):
        return self._body


class WorkerApiTests(unittest.TestCase):
    def setUp(self):
        self.drivers = []

        def factory():
            driver = WorkerFakeDriver()
            self.drivers.append(driver)
            return driver

        self.worker = create_worker_app(factory, max_sessions=1)
        self.client = self.worker.test_client()

    def create_session(self):
        response = self.client.post("/sessions")
        self.assertEqual(response.status_code, 201)
        return response.get_json()["session_id"]

    def test_lifecycle_cancel_and_capacity(self):
        session_id = self.create_session()

        self.assertEqual(
            self.client.post("/sessions").status_code, 429
        )

        response = self.client.post(
            f"/sessions/{session_id}/actions",
            json={
                "action": "navigate",
                "arguments": {"url": "https://example.com"},
            },
        )
        self.assertEqual(response.status_code, 200)
        snapshot = response.get_json()["outcome"]["snapshot"]
        self.assertEqual(snapshot["title"], "Page")
        self.assertEqual(snapshot["origin"], "untrusted_web_page")

        response = self.client.post(
            f"/sessions/{session_id}/actions",
            json={"action": "click", "arguments": {"selector": "a"}},
        )
        self.assertEqual(response.status_code, 409)

        self.assertEqual(
            self.client.post(f"/sessions/{session_id}/cancel").status_code,
            200,
        )
        response = self.client.post(
            f"/sessions/{session_id}/actions",
            json={"action": "inspect", "arguments": {}},
        )
        self.assertEqual(response.status_code, 409)

        self.assertEqual(
            self.client.delete(f"/sessions/{session_id}").status_code, 200
        )
        self.assertTrue(self.drivers[0].closed)
        self.assertEqual(
            self.client.post(
                f"/sessions/{session_id}/actions",
                json={"action": "inspect"},
            ).status_code,
            404,
        )

    def test_health(self):
        response = self.client.get("/health")
        self.assertEqual(response.get_json()["status"], "healthy")


class RemoteDriverTests(unittest.TestCase):
    def setUp(self):
        self.driver = RemoteBrowserDriver(
            "http://worker.test:5055", user_id=1
        )

    def test_actions_reuse_one_worker_session(self):
        responses = [
            FakeHttpResponse(201, {"session_id": "bw_1"}),
            FakeHttpResponse(200, {
                "outcome": {
                    "snapshot": {
                        "url": "https://example.com",
                        "title": "Example",
                        "text": "hi",
                    }
                }
            }),
            FakeHttpResponse(200, {
                "outcome": {
                    "snapshot": {
                        "url": "https://example.com",
                        "title": "Example 2",
                        "text": "hi2",
                    }
                }
            }),
        ]
        with patch(
            "app.services.browser.remote_driver.requests.post",
            side_effect=responses,
        ) as post:
            page = self.driver.open("https://example.com")
            second = self.driver.inspect()

        self.assertEqual(page.title, "Example")
        self.assertEqual(page.driver, "remote")
        self.assertEqual(second.title, "Example 2")
        self.assertEqual(post.call_count, 3)
        self.assertEqual(self.driver.session_id, "bw_1")

    def test_worker_errors(self):
        with patch(
            "app.services.browser.remote_driver.requests.post",
            side_effect=[
                FakeHttpResponse(201, {"session_id": "bw_1"}),
                FakeHttpResponse(409, {"error": "not supported"}),
            ],
        ):
            with self.assertRaises(BrowserActionUnsupported):
                self.driver.open("https://example.com")

        self.driver.session_id = None
        with patch(
            "app.services.browser.remote_driver.requests.post",
            side_effect=[
                FakeHttpResponse(201, {"session_id": "bw_2"}),
                FakeHttpResponse(502, {"error": "browser failed"}),
            ],
        ):
            with self.assertRaises(BrowserError):
                self.driver.open("https://example.com")

        self.driver.session_id = None
        with patch(
            "app.services.browser.remote_driver.requests.post",
            side_effect=requests_module.ConnectionError("down"),
        ):
            with self.assertRaises(BrowserError) as caught:
                self.driver.open("https://example.com")
        self.assertIn("unavailable", str(caught.exception).lower())

    def test_close_deletes_the_worker_session(self):
        with patch(
            "app.services.browser.remote_driver.requests.post",
            return_value=FakeHttpResponse(201, {"session_id": "bw_9"}),
        ), patch(
            "app.services.browser.remote_driver.requests.delete"
        ) as delete:
            self.driver._ensure_session()
            self.driver.close()

        delete.assert_called_once()
        self.assertIsNone(self.driver.session_id)


class IsolationGateTests(unittest.TestCase):
    def setUp(self):
        BrowserSessionManager.reset()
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
        db.session.add(self.user)
        db.session.commit()

        self.client = self.app.test_client()
        self.headers = {
            "Authorization": (
                "Bearer " + create_access_token(identity=str(self.user.id))
            )
        }

    def tearDown(self):
        BrowserSessionManager.reset()
        db.session.remove()
        db.drop_all()
        self.ctx.pop()

    def test_requires_isolated_worker_when_local_driver_disabled(self):
        self.app.config["BROWSER_ALLOW_LOCAL_DRIVER"] = False
        self.app.config["BROWSER_WORKER_URL"] = ""

        response = self.client.post(
            "/api/browser/sessions", headers=self.headers, json={}
        )

        self.assertEqual(response.status_code, 503)
        self.assertIn(
            "isolated browser worker",
            response.get_json()["message"].lower(),
        )

    def test_uses_remote_worker_when_configured(self):
        self.app.config["BROWSER_ALLOW_LOCAL_DRIVER"] = False
        self.app.config["BROWSER_WORKER_URL"] = "http://worker.test:5055"

        response = self.client.post(
            "/api/browser/sessions", headers=self.headers, json={}
        )

        self.assertEqual(response.status_code, 201)
        self.assertEqual(
            response.get_json()["session"]["driver"], "remote"
        )

    def test_local_driver_is_a_development_default(self):
        response = self.client.post(
            "/api/browser/sessions", headers=self.headers, json={}
        )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(
            response.get_json()["session"]["driver"], "http"
        )


if __name__ == "__main__":
    unittest.main()
