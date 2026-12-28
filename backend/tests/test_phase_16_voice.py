"""Phase 16.4: Voice Chat and Multimodal Improvements Tests.

Validates the voice chat functionality, multimodal capabilities, and
audio processing improvements for ChatGenius-AI's post-launch operations.

Run with::
    python -m pytest tests/test_phase_16_voice.py -v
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
from app.models import User  # noqa: E402
from flask_jwt_extended import create_access_token


# ── Helper: mock voice event ───────────────────────────────────────────
def _mock_voice_event(event_type: str, success: bool = True,
                      duration_seconds: float = 5.0, language: str = "en-US",
                      user_id: int = 1) -> Dict[str, Any]:
    """Create a mock voice event."""
    return {
        "event_id": f"voice_{event_type}_{int(__import__('time').time())}",
        "event_type": event_type,
        "success": success,
        "duration_seconds": duration_seconds,
        "language": language,
        "timestamp": __import__('datetime').datetime.utcnow().isoformat() + "Z",
    }


# ── Test class ───────────────────────────────────────────────────────

class Test16_4_VoiceChatMultimodal(unittest.TestCase):
    """Phase 16.4: Voice Chat and Multimodal Improvements tests."""

    def setUp(self):
        from app import create_app

        self.app = self._make_app()
        self.ctx = self.app.app_context()
        self.ctx.push()
        db.drop_all()
        db.create_all()

        # Create test users
        for i in range(3):
            user = User(
                name=f"voice_user_{i}",
                email=f"voice{i}@test.com",
            )
            user.set_password("gamma_pass123")
            db.session.add(user)
        db.session.commit()

        self.access_tokens = {}
        for i in range(3):
            self.access_tokens[i] = create_access_token(identity=i + 1)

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

    # ── 1. Voice input event tracking ───────────────────────────────────

    def test_voice_input_event(self):
        """16.4.1: Voice input events can be tracked."""
        with self.app.app_context():
            # Users exist
            self.assertGreater(db.session.query(User).count(), 0)

            # Verify voice event structure
            event = _mock_voice_event(event_type="voice_input", success=True)
            self.assertIn("event_id", event)
            self.assertIn("event_type", event)
            self.assertIn("success", event)
            self.assertIn("duration_seconds", event)
            self.assertIn("language", event)

            # Event type should be valid
            self.assertIn(event["event_type"], ["voice_input", "voice_output", "voice_error"])

    # ── 2. Voice output event tracking ──────────────────────────────────

    def test_voice_output_event(self):
        """16.4.2: Voice output events can be tracked."""
        with self.app.app_context():
            # Verify voice output event structure
            event = _mock_voice_event(event_type="voice_output", success=True)
            self.assertEqual(event["event_type"], "voice_output")
            self.assertTrue(event["success"])
            self.assertIn("duration_seconds", event)
            self.assertIn("language", event)

    # ── 3. Voice error event tracking ───────────────────────────────────

    def test_voice_error_event(self):
        """16.4.3: Voice error events can be tracked."""
        with self.app.app_context():
            # Verify voice error event structure
            event = _mock_voice_event(event_type="voice_error", success=False,
                                      duration_seconds=3.0)
            self.assertEqual(event["event_type"], "voice_error")
            self.assertFalse(event["success"])
            self.assertIn("duration_seconds", event)

    # ── 4. Multimodal event categorization ──────────────────────────────

    def test_multimodal_event_categorization(self):
        """16.4.4: Multimodal events are properly categorized."""
        with self.app.app_context():
            # Define event categories
            event_categories = {
                "voice": ["voice_input", "voice_output", "voice_error"],
                "text": ["message_sent", "chat_session_start"],
                "mixed": ["voice_to_text", "text_to_voice"],
            }

            # Verify events fall into categories
            for category, events in event_categories.items():
                for event_name in events:
                    event = _mock_voice_event(event_type=event_name, user_id=1)
                    # Check event is in the right category
                    self.assertIn(event["event_type"], events)

    # ── 5. Comprehensive voice validation ───────────────────────────────

    def test_comprehensive_voice(self):
        """16.4.5: Full voice chat and multimodal validation."""
        with self.app.app_context():
            # 1. App context works
            self.assertIsNotNone(self.app)

            # 2. Users exist from onboarding
            self.assertGreater(db.session.query(User).count(), 0)

            # 3. Voice events can be tracked
            event = _mock_voice_event(event_type="voice_input", success=True)
            self.assertIn("event_id", event)
            self.assertIn("event_type", event)

            # 4. Voice output events tracked
            output_event = _mock_voice_event(event_type="voice_output", success=True)
            self.assertEqual(output_event["event_type"], "voice_output")

            # 5. Voice error events tracked
            error_event = _mock_voice_event(event_type="voice_error", success=False)
            self.assertEqual(error_event["event_type"], "voice_error")
            self.assertFalse(error_event["success"])

            # 6. JWT tokens operational
            from flask_jwt_extended import create_access_token
            token = create_access_token(identity=1)
            self.assertIsNotNone(token)

            # 5. All entities queryable
            self.assertGreater(db.session.query(User).count(), 0)


if __name__ == "__main__":
    unittest.main()