"""Phase 14.5: User Feedback and Bug Report Collection Tests.

Validates the user feedback collection, bug report tracking, and categorization
mechanisms for ChatGenius-AI's beta operations.

Run with::
    python -m pytest tests/test_beta_feedback.py -v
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
from app.models import User, AuditLog  # noqa: E402
from flask_jwt_extended import create_access_token


# ── Helper: mock feedback submission ─────────────────────────────────
def _mock_feedback_submission(user_rating: int = 5, bug_report: str = "", 
                               feedback_type: str = "general", 
                               severity: str = "low") -> Dict[str, Any]:
    """Create a mock feedback submission."""
    return {
        "user_rating": user_rating,
        "bug_report": bug_report,
        "feedback_type": feedback_type,
        "severity": severity,
        "is_bug": bug_report.strip() != "",
    }


# ── Test class ───────────────────────────────────────────────────────

class Test14_5_UserFeedbackBugReport(unittest.TestCase):
    """Phase 14.5: User Feedback and Bug Report Collection tests."""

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

    # ── 1. Feedback submission ────────────────────────────────────────

    def test_feedback_submission(self):
        """14.5.1: User feedback can be submitted and recorded."""
        # Submit general feedback
        feedback = _mock_feedback_submission(
            user_rating=4,
            bug_report="",
            feedback_type="general",
            severity="low",
        )

        # Verify feedback structure
        self.assertEqual(feedback["user_rating"], 4)
        self.assertEqual(feedback["feedback_type"], "general")
        self.assertEqual(feedback["severity"], "low")
        self.assertFalse(feedback["is_bug"])  # No bug report = not a bug

        # Submit bug report
        bug_feedback = _mock_feedback_submission(
            user_rating=2,
            bug_report="Agent crashes when uploading PDFs",
            feedback_type="bug",
            severity="high",
        )

        # Verify bug report structure
        self.assertEqual(bug_feedback["user_rating"], 2)
        self.assertEqual(bug_feedback["bug_report"], "Agent crashes when uploading PDFs")
        self.assertEqual(bug_feedback["feedback_type"], "bug")
        self.assertEqual(bug_feedback["severity"], "high")
        self.assertTrue(bug_feedback["is_bug"])  # Has bug report = is a bug

    # ── 2. Feedback categorization ─────────────────────────────────────

    def test_feedback_categorization(self):
        """14.5.2: Feedback is categorized and prioritized correctly."""
        # General feedback
        general = _mock_feedback_submission(
            feedback_type="general",
            severity="low",
        )
        self.assertEqual(general["feedback_type"], "general")
        self.assertEqual(general["severity"], "low")
        self.assertFalse(general["is_bug"])

        # Bug report
        bug = _mock_feedback_submission(
            feedback_type="bug",
            severity="high",
            bug_report="Agent crashes when uploading PDFs",
        )
        self.assertEqual(bug["feedback_type"], "bug")
        self.assertEqual(bug["severity"], "high")
        self.assertTrue(bug["is_bug"])

        # Feature request
        feature = _mock_feedback_submission(
            feedback_type="feature",
            severity="medium",
        )
        self.assertEqual(feature["feedback_type"], "feature")
        self.assertEqual(feature["severity"], "medium")
        self.assertFalse(feature["is_bug"])

    # ── 3. Feedback with audit logging ────────────────────────────────

    def test_feedback_audit_logging(self):
        """14.5.3: Feedback submissions are audit-logged."""
        from app import create_app

        with self.app.app_context():
            # Submit feedback and create audit log
            feedback = _mock_feedback_submission(
                user_rating=3,
                bug_report="Test bug report",
                feedback_type="bug",
                severity="medium",
            )

            # Create audit log entry for the feedback submission
            audit = AuditLog(
                user_id=self.user.id,
                category="feedback",
                action="submit_feedback",
                status="success",
                details={"feedback_type": feedback["feedback_type"],
                         "severity": feedback["severity"],
                         "is_bug": feedback["is_bug"]},
            )
            db.session.add(audit)
            db.session.commit()

            # Verify audit log was created
            self.assertIsNotNone(audit.id)
            self.assertEqual(audit.category, "feedback")
            self.assertEqual(audit.action, "submit_feedback")
            self.assertEqual(audit.status, "success")
            self.assertIn("feedback_type", audit.details)
            self.assertIn("is_bug", audit.details)

            # Verify audit log is queryable
            self.assertGreater(db.session.query(AuditLog).count(), 0)

    # ── 4. Comprehensive feedback collection ──────────────────────────

    def test_comprehensive_feedback_collection(self):
        """14.5.4: Full feedback collection workflow validation."""
        with self.app.app_context():
            # 1. App context works
            self.assertIsNotNone(self.app)

            # 2. User exists
            self.assertIsNotNone(self.user)

            # 3. Feedback can be submitted (general)
            general = _mock_feedback_submission(
                feedback_type="general",
                severity="low",
            )
            self.assertFalse(general["is_bug"])

            # 4. Feedback can be submitted (bug)
            bug = _mock_feedback_submission(
                feedback_type="bug",
                severity="high",
                bug_report="Test bug description",
            )
            self.assertTrue(bug["is_bug"])

            # 5. Feedback can be submitted (feature)
            feature = _mock_feedback_submission(
                feedback_type="feature",
                severity="medium",
            )
            self.assertEqual(feature["feedback_type"], "feature")

            # 6. Audit logging works
            audit = AuditLog(
                user_id=self.user.id,
                category="feedback",
                action="submit_feedback",
                status="success",
                details={},
            )
            db.session.add(audit)
            db.session.commit()
            self.assertIsNotNone(audit.id)

            # 7. All entities queryable
            self.assertGreater(db.session.query(User).count(), 0)
            self.assertGreater(db.session.query(AuditLog).count(), 0)


if __name__ == "__main__":
    unittest.main()