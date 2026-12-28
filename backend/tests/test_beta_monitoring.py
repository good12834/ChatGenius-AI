"""Phase 14.2: Monitor Real Conversations Tests.

Validates the conversation monitoring, audit logging, and usage tracking
infrastructure for ChatGenius-AI's beta operations.

Run with::
    python -m pytest tests/test_beta_monitoring.py -v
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
from app.models import User, Conversation, AuditLog, UsageLog  # noqa: E402
from flask_jwt_extended import create_access_token


# ── Test class ───────────────────────────────────────────────────────

class Test14_2_MonitorRealConversations(unittest.TestCase):
    """Phase 14.2: Monitor Real Conversations tests."""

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

    # ── 1. Conversation creation ──────────────────────────────────────

    def test_conversation_creation(self):
        """14.2.1: Conversations can be created and linked to users."""
        from app import create_app

        with self.app.app_context():
            # Create a conversation
            conversation = Conversation(
                user_id=self.user.id,
                title="Beta Test Conversation",
                is_archived=False,
                memory_enabled=True,
            )
            db.session.add(conversation)
            db.session.commit()

            # Verify it was created
            self.assertIsNotNone(conversation.id)
            self.assertEqual(conversation.user_id, self.user.id)
            self.assertEqual(conversation.title, "Beta Test Conversation")
            self.assertTrue(conversation.memory_enabled)
            self.assertFalse(conversation.is_archived)

    # ── 2. Audit logging ─────────────────────────────────────────────

    def test_audit_log_creation(self):
        """14.2.2: Audit logs can be created for chat actions."""
        from app import create_app

        with self.app.app_context():
            # Create an audit log entry for a chat action
            audit_entry = AuditLog(
                user_id=self.user.id,
                category="chat",
                action="send_message",
                status="success",
                details={"message_length": 50, "conversation_id": 1},
            )
            db.session.add(audit_entry)
            db.session.commit()

            # Verify it was created
            self.assertIsNotNone(audit_entry.id)
            self.assertEqual(audit_entry.category, "chat")
            self.assertEqual(audit_entry.action, "send_message")
            self.assertEqual(audit_entry.status, "success")
            self.assertIn("message_length", audit_entry.details)

    # ── 3. Usage tracking ────────────────────────────────────────────

    def test_usage_tracking(self):
        """14.2.3: Usage can be tracked (tokens, response time)."""
        from app import create_app

        with self.app.app_context():
            # Create a usage log entry
            usage_entry = UsageLog(
                user_id=self.user.id,
                conversation_id=1,
                model_id=1,
                input_tokens=100,
                output_tokens=50,
                request_type="chat",
                status="success",
                response_time_ms=1500,
            )
            db.session.add(usage_entry)
            db.session.commit()

            # Verify it was created
            self.assertIsNotNone(usage_entry.id)
            self.assertEqual(usage_entry.input_tokens, 100)
            self.assertEqual(usage_entry.output_tokens, 50)
            self.assertEqual(usage_entry.request_type, "chat")
            self.assertEqual(usage_entry.status, "success")
            self.assertEqual(usage_entry.response_time_ms, 1500)

    # ── 4. Conversation with messages ────────────────────────────────

    def test_conversation_with_messages(self):
        """14.2.4: Conversations can have messages tracked."""
        from app import create_app

        with self.app.app_context():
            # Create a conversation
            conversation = Conversation(
                user_id=self.user.id,
                title="Message Test",
                is_archived=False,
                memory_enabled=True,
            )
            db.session.add(conversation)
            db.session.commit()

            # Verify conversation has no messages initially
            self.assertEqual(len(conversation.messages), 0)

            # The relationship is set up for cascade delete-orphan
            self.assertIsNotNone(conversation.messages)

    # ── 5. Comprehensive monitoring validation ──────────────────────

    def test_comprehensive_monitoring(self):
        """14.2.5: Full monitoring infrastructure validation."""
        with self.app.app_context():
            # 1. App context works
            self.assertIsNotNone(self.app)

            # 2. Users exist
            self.assertIsNotNone(self.user)

            # 3. Conversations can be created
            conversation = Conversation(
                user_id=self.user.id,
                title="Full Test",
                is_archived=False,
                memory_enabled=True,
            )
            db.session.add(conversation)
            db.session.commit()
            self.assertIsNotNone(conversation.id)

            # 4. Audit logs can be created
            audit = AuditLog(
                user_id=self.user.id,
                category="chat",
                action="send_message",
                status="success",
                details={"test": True},
            )
            db.session.add(audit)
            db.session.commit()
            self.assertIsNotNone(audit.id)

            # 5. Usage can be tracked
            usage = UsageLog(
                user_id=self.user.id,
                conversation_id=conversation.id,
                model_id=1,
                input_tokens=50,
                output_tokens=25,
                request_type="chat",
                status="success",
                response_time_ms=1000,
            )
            db.session.add(usage)
            db.session.commit()
            self.assertIsNotNone(usage.id)

            # 6. All entities are queryable
            self.assertGreater(db.session.query(Conversation).count(), 0)
            self.assertGreater(db.session.query(AuditLog).count(), 0)
            self.assertGreater(db.session.query(UsageLog).count(), 0)


if __name__ == "__main__":
    unittest.main()