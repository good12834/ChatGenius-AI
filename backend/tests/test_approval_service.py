import os
import sys
import threading
import time
import unittest

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from config import Config  # noqa: E402

Config.SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
Config.JWT_SECRET_KEY = "test-jwt-secret-key-for-unit-tests"
Config.SECRET_KEY = "test-secret-key"

from app import create_app  # noqa: E402
from app.models import User  # noqa: E402
from app.services.approval_service import (  # noqa: E402
    ApprovalError,
    ApprovalForbidden,
    ApprovalNotFound,
    ApprovalService,
)
from extensions import db  # noqa: E402
from flask_jwt_extended import create_access_token  # noqa: E402


class ApprovalServiceTests(unittest.TestCase):
    def setUp(self):
        self.app = create_app()
        self.app.config.update(
            TESTING=True,
            SQLALCHEMY_DATABASE_URI="sqlite:///:memory:",
            JWT_SECRET_KEY="test-jwt-secret-key-for-unit-tests",
            SECRET_KEY="test-secret-key",
            AGENT_HUMAN_APPROVAL_ENABLED=True,
            AGENT_APPROVAL_TIMEOUT_SECONDS=2,
        )
        self.ctx = self.app.app_context()
        self.ctx.push()
        db.drop_all()
        db.create_all()
        ApprovalService.reset()

        self.user = User(
            name="alice",
            email="alice@example.com",
            password_hash="hashed",
            is_active=True,
        )
        self.other = User(
            name="bob",
            email="bob@example.com",
            password_hash="hashed",
            is_active=True,
        )
        db.session.add_all([self.user, self.other])
        db.session.commit()
        self.client = self.app.test_client()

    def tearDown(self):
        ApprovalService.reset()
        db.session.remove()
        db.drop_all()
        self.ctx.pop()

    def _resolve_later(self, approval_id, user_id, decision="approve", delay=0.05):
        def worker():
            time.sleep(delay)
            ApprovalService.resolve(approval_id, user_id, decision)

        thread = threading.Thread(target=worker)
        thread.start()
        return thread

    def test_approved_request(self):
        request = ApprovalService.open_request(
            user_id=self.user.id,
            tool_name="calculation",
            arguments={"code": "2 + 2"},
            conversation_id=7,
        )
        self.assertEqual(request["status"], "pending")
        self.assertEqual(request["tool_name"], "calculation")

        thread = self._resolve_later(request["approval_id"], self.user.id)
        outcome = ApprovalService.wait_for(request["approval_id"])
        thread.join(5)

        self.assertTrue(outcome["approved"])
        self.assertEqual(outcome["decision"], "approved")
        self.assertEqual(ApprovalService.pending(self.user.id), [])

    def test_denied_request(self):
        request = ApprovalService.open_request(
            user_id=self.user.id, tool_name="calculation"
        )
        thread = self._resolve_later(
            request["approval_id"], self.user.id, decision="deny"
        )
        outcome = ApprovalService.wait_for(request["approval_id"])
        thread.join(5)

        self.assertFalse(outcome["approved"])
        self.assertEqual(outcome["decision"], "denied")

    def test_timeout_is_a_denial(self):
        self.app.config["AGENT_APPROVAL_TIMEOUT_SECONDS"] = 1
        request = ApprovalService.open_request(
            user_id=self.user.id, tool_name="calculation"
        )
        started = time.monotonic()
        outcome = ApprovalService.wait_for(request["approval_id"])
        elapsed = time.monotonic() - started

        self.assertFalse(outcome["approved"])
        self.assertEqual(outcome["reason"], "Approval timed out.")
        self.assertGreaterEqual(elapsed, 0.9)

    def test_ownership_and_unknown_ids(self):
        request = ApprovalService.open_request(
            user_id=self.user.id, tool_name="calculation"
        )
        with self.assertRaises(ApprovalForbidden):
            ApprovalService.resolve(
                request["approval_id"], self.other.id, "approve"
            )
        with self.assertRaises(ApprovalNotFound):
            ApprovalService.resolve("ap_missing", self.user.id, "approve")

        # A forbidden attempt does not resolve the request.
        self.assertEqual(len(ApprovalService.pending(self.user.id)), 1)
        ApprovalService.resolve(
            request["approval_id"], self.user.id, "approve"
        )

    def test_invalid_and_duplicate_decisions(self):
        request = ApprovalService.open_request(
            user_id=self.user.id, tool_name="calculation"
        )
        with self.assertRaises(ValueError):
            ApprovalService.resolve(
                request["approval_id"], self.user.id, "maybe"
            )

        ApprovalService.resolve(
            request["approval_id"], self.user.id, "approve"
        )
        with self.assertRaises(ApprovalError):
            ApprovalService.resolve(
                request["approval_id"], self.user.id, "deny"
            )

    def test_http_approval_endpoints(self):
        request = ApprovalService.open_request(
            user_id=self.user.id,
            tool_name="calculation",
            arguments={"code": "2 + 2"},
        )
        token = create_access_token(identity=str(self.user.id))
        headers = {"Authorization": f"Bearer {token}"}

        response = self.client.get("/api/agent/approvals", headers=headers)
        self.assertEqual(response.status_code, 200)
        data = response.get_json()
        self.assertEqual(data["count"], 1)
        self.assertEqual(
            data["approvals"][0]["approval_id"], request["approval_id"]
        )

        # Another user cannot see or resolve it.
        other_token = create_access_token(identity=str(self.other.id))
        other_headers = {"Authorization": f"Bearer {other_token}"}
        other_list = self.client.get(
            "/api/agent/approvals", headers=other_headers
        ).get_json()
        self.assertEqual(other_list["count"], 0)

        response = self.client.post(
            f"/api/agent/approvals/{request['approval_id']}",
            headers=other_headers,
            json={"decision": "approve"},
        )
        self.assertEqual(response.status_code, 403)

        response = self.client.post(
            f"/api/agent/approvals/{request['approval_id']}",
            headers=headers,
            json={"decision": "approve", "reason": "looks safe"},
        )
        self.assertEqual(response.status_code, 200)
        approval = response.get_json()["approval"]
        self.assertEqual(approval["status"], "approved")
        self.assertEqual(approval["reason"], "looks safe")

        outcome = ApprovalService.wait_for(request["approval_id"])
        self.assertTrue(outcome["approved"])

        response = self.client.post(
            f"/api/agent/approvals/{request['approval_id']}",
            headers=headers,
            json={"decision": "approve"},
        )
        self.assertEqual(response.status_code, 404)

        response = self.client.post(
            "/api/agent/approvals/ap_missing",
            headers=headers,
            json={"decision": "approve"},
        )
        self.assertEqual(response.status_code, 404)

        response = self.client.post(
            "/api/agent/approvals",
            headers=headers,
            json={},
        )
        self.assertEqual(response.status_code, 405)


if __name__ == "__main__":
    unittest.main()
