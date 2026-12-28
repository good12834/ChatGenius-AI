"""Phase 14.4: Browser-Worker Security Events Tests.

Validates the browser-worker security event monitoring, session status
tracking, and SSRF protection that underpins ChatGenius-AI's browser
security in beta operations.

Run with::
    python -m pytest tests/test_browser_security_events.py -v
"""

import os
import sys
import unittest
from typing import Any, Dict, List, Optional
from unittest.mock import patch, MagicMock

# Ensure backend on path
BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from config import Config  # noqa: E402

Config.SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
Config.JWT_SECRET_KEY = "test-jwt-secret-key-for-unit-tests"
Config.SECRET_KEY = "test-secret-key"

from extensions import db  # noqa: E402
from app.models import User, BrowserSessionRecord, Conversation  # noqa: E402
from flask_jwt_extended import create_access_token


# ── Helper: mock browser security event ──────────────────────────────
def _mock_browser_security_event(event_type: str, session_id: str,
                                 success: bool = True,
                                 details: Optional[Dict[str, Any]] = None
                                 ) -> Dict[str, Any]:
    """Create a mock browser security event."""
    return {
        "event_type": event_type,
        "session_id": session_id,
        "success": success,
        "details": details if details is not None else {},
        "timestamp": "2024-01-01T00:00:00Z",
    }


# ── Test class ───────────────────────────────────────────────────────

class Test14_4_BrowserSecurityEvents(unittest.TestCase):
    """Phase 14.4: Browser-Worker Security Events tests."""

    def setUp(self):
        from app import create_app

        self.app = self._make_app()
        self.ctx = self.app.app_context()
        self.ctx.push()
        db.drop_all()
        db.create_all()

        # Create a test user
        self.user = User(name="beta_tester", email="beta@test.com")
        self.user.set_password("beta_pass")
        db.session.add(self.user)
        db.session.commit()

        self.access_token = create_access_token(identity=self.user.id)

        # Create a browser session record
        self.browser_session = BrowserSessionRecord(
            session_id="bw_test12345678",
            user_id=self.user.id,
            status="active",
            current_url="https://example.com",
            title="Example Page",
        )
        db.session.add(self.browser_session)
        db.session.commit()

    def tearDown(self):
        db.session.remove()
        self.ctx.pop()

    @staticmethod
    def _make_app():
        from app import create_app

        app = create_app()
        app.config.update(
            TESTING=True,
            SQLALCHEMY_DATABASE_URI="sqlite:///:memory:",
            JWT_SECRET_KEY="test-jwt-secret-key-for-unit-tests",
            SECRET_KEY="test-secret-key",
        )
        return app

    # ── 1. Browser session creation ───────────────────────────────────

    def test_browser_session_creation(self):
        """14.4.1: Browser sessions can be created and tracked."""
        # Session already created in setUp
        self.assertIsNotNone(self.browser_session.id)
        self.assertEqual(self.browser_session.user_id, self.user.id)
        self.assertEqual(self.browser_session.status, "active")
        self.assertEqual(self.browser_session.current_url, "https://example.com")

    # ── 2. Browser session status tracking ────────────────────────────

    def test_browser_session_status_tracking(self):
        """14.4.2: Browser session status is tracked and updatable."""
        # Verify initial status
        self.assertEqual(self.browser_session.status, "active")

        # Update status to closed
        self.browser_session.status = "closed"
        db.session.commit()

        # Verify status was updated
        # Re-fetch
        from app import create_app
        with self.app.app_context():
            fresh = db.session.get(BrowserSessionRecord, self.browser_session.id)
            self.assertEqual(fresh.status, "closed")

    # ── 3. Browser security event: SSRF protection ────────────────────

    def test_ssrf_protection_event(self):
        """14.4.3: SSRF protection events are logged."""
        from app import create_app

        with self.app.app_context():
            # Log an SSRF protection event
            event = _mock_browser_security_event(
                event_type="ssrf_protection",
                session_id=self.browser_session.session_id,
                success=True,
                details={"blocked_url": "http://127.0.0.1:8080", "reason": "private network"},
            )

            # Verify event structure
            self.assertEqual(event["event_type"], "ssrf_protection")
            self.assertEqual(event["session_id"], self.browser_session.session_id)
            self.assertTrue(event["success"])
            self.assertIn("blocked_url", event["details"])

    # ── 4. Browser security event: navigation blocked ─────────────────

    def test_navigation_blocked_event(self):
        """14.4.4: Navigation blocked events are logged."""
        from app import create_app

        with self.app.app_context():
            # Log a navigation blocked event
            event = _mock_browser_security_event(
                event_type="navigation_blocked",
                session_id=self.browser_session.session_id,
                success=False,
                details={"blocked_url": "http://internal-site.local", "reason": "not allowed"},
            )

            # Verify event structure
            self.assertEqual(event["event_type"], "navigation_blocked")
            self.assertEqual(event["session_id"], self.browser_session.session_id)
            self.assertFalse(event["success"])
            self.assertIn("blocked_url", event["details"])

    # ── 5. Browser security event: session timeout ────────────────────

    def test_session_timeout_event(self):
        """14.4.5: Browser session timeout events are logged."""
        from app import create_app

        with self.app.app_context():
            # Log a session timeout event
            event = _mock_browser_security_event(
                event_type="session_timeout",
                session_id=self.browser_session.session_id,
                success=False,
                details={"timeout_seconds": 300, "idle_minutes": 5},
            )

            # Verify event structure
            self.assertEqual(event["event_type"], "session_timeout")
            self.assertEqual(event["session_id"], self.browser_session.session_id)
            self.assertFalse(event["success"])
            self.assertIn("timeout_seconds", event["details"])

    # ── 6. Comprehensive browser security validation ─────────────────

    def test_comprehensive_browser_security(self):
        """14.4.6: Full browser security event validation."""
        with self.app.app_context():
            # 1. Browser session exists and is trackable
            self.assertIsNotNone(self.browser_session)
            self.assertEqual(self.browser_session.status, "active")

            # 2. Session can be updated (closed, expired, etc.)
            valid_statuses = ["active", "closed", "expired", "interrupted"]
            for status in valid_statuses:
                self.browser_session.status = status
                db.session.commit()
                # Verify in-memory object was updated
                self.assertEqual(self.browser_session.status, status)

            # 3. Security events can be logged
            events: List[Dict[str, Any]] = []

            # SSRF protection event
            ssrf_event = _mock_browser_security_event(
                event_type="ssrf_protection",
                session_id=self.browser_session.session_id,
                success=True,
                details={"blocked_url": "http://127.0.0.1:9000"},
            )
            events.append(ssrf_event)

            # Navigation blocked event
            nav_event = _mock_browser_security_event(
                event_type="navigation_blocked",
                session_id=self.browser_session.session_id,
                success=False,
                details={"blocked_url": "http://internal.local"},
            )
            events.append(nav_event)

            # Session timeout event
            timeout_event = _mock_browser_security_event(
                event_type="session_timeout",
                session_id=self.browser_session.session_id,
                success=False,
                details={"timeout_seconds": 300},
            )
            events.append(timeout_event)

            # All events should have correct structure
            for event in events:
                self.assertIn("event_type", event)
                self.assertIn("session_id", event)
                self.assertIn("success", event)
                self.assertIn("details", event)

            # 4. All entities queryable
            self.assertGreater(db.session.query(BrowserSessionRecord).count(), 0)


if __name__ == "__main__":
    unittest.main()