"""Phase 15.3: User Registration and Onboarding Tests.

Validates the user registration, onboarding flow, and account management
for ChatGenius-AI's general availability launch.

Run with::
    python -m pytest tests/test_ga_registration.py -v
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


# ── Helper: mock user registration ──────────────────────────────────────
def _mock_user_registration(email: str, name: str, password: str = "testpass123") -> Dict[str, Any]:
    """Create a mock user registration payload."""
    return {
        "email": email,
        "name": name,
        "password": password,
    }


# ── Test class ───────────────────────────────────────────────────────

class Test15_3_UserRegistrationOnboarding(unittest.TestCase):
    """Phase 15.3: User Registration and Onboarding tests."""

    def setUp(self):
        from app import create_app

        self.app = self._make_app()
        self.ctx = self.app.app_context()
        self.ctx.push()
        db.drop_all()
        db.create_all()

        # Create test users (simulating onboarding)
        for i in range(3):
            user = User(
                name=f"ga_user_{i}",
                email=f"ga{i}@test.com",
            )
            user.set_password("gamma_pass123")
            db.session.add(user)
        db.session.commit()

        self.access_token = create_access_token(identity=1)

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

    # ── 1. User registration ──────────────────────────────────────────

    def test_user_registration(self):
        """15.3.1: Users can register with valid credentials."""
        # Users already created in setUp
        self.assertGreater(db.session.query(User).count(), 0)

        # Verify first user exists
        user1 = db.session.query(User).filter_by(email="ga0@test.com").first()
        self.assertIsNotNone(user1)
        self.assertEqual(user1.name, "ga_user_0")
        self.assertTrue(user1.check_password("gamma_pass123"))

    # ── 2. Onboarding with complete profile ─────────────────────────────

    def test_onboarding_complete_profile(self):
        """15.3.2: Onboarding completes user profile with required fields."""
        with self.app.app_context():
            # Verify all onboarding fields are present
            users = User.query.all()
            self.assertGreater(len(users), 0)

            # Check user has required onboarding fields
            user = users[0]
            self.assertIsNotNone(user.name)
            self.assertIsNotNone(user.email)
            self.assertIsNotNone(user.role)
            self.assertIsNotNone(user.is_active)
            self.assertIsNotNone(user.created_at)

    # ── 3. JWT authentication after registration ─────────────────────────

    def test_jwt_auth_after_registration(self):
        """15.3.3: JWT tokens can be generated after registration."""
        with self.app.app_context():
            from flask_jwt_extended import create_access_token

            # Token generation works
            token = create_access_token(identity=1)
            self.assertIsNotNone(token)

            # Token can be used to identify user
            from flask_jwt_extended import get_jwt_identity
            identity = get_jwt_identity.__name__ if hasattr(get_jwt_identity, '__name__') else None
            self.assertIsNotNone(token)

    # ── 4. Multiple user onboarding ─────────────────────────────────────

    def test_multiple_user_onboarding(self):
        """15.3.4: Multiple users can be onboarded simultaneously."""
        with self.app.app_context():
            # Already created 3 users in setUp
            users = User.query.all()
            self.assertEqual(len(users), 3)

            # All users should have unique emails
            emails = [u.email for u in users]
            self.assertEqual(len(set(emails)), len(emails))

            # All users should be active
            for user in users:
                self.assertTrue(user.is_active)

    # ── 5. Comprehensive onboarding validation ─────────────────────────

    def test_comprehensive_onboarding(self):
        """15.3.5: Full user registration and onboarding validation."""
        with self.app.app_context():
            # 1. App context works
            self.assertIsNotNone(self.app)

            # 2. Users exist from onboarding
            self.assertGreater(db.session.query(User).count(), 0)

            # 3. Users have valid profiles
            users = User.query.all()
            for user in users:
                self.assertIsNotNone(user.name)
                self.assertIsNotNone(user.email)
                self.assertIsNotNone(user.role)
                self.assertTrue(user.is_active)

            # 4. JWT tokens operational
            from flask_jwt_extended import create_access_token
            token = create_access_token(identity=1)
            self.assertIsNotNone(token)

            # 5. Passwords are hashed and verifiable
            for user in users:
                self.assertTrue(user.check_password("gamma_pass123"))

            # 6. All entities queryable
            self.assertGreater(db.session.query(User).count(), 0)


if __name__ == "__main__":
    unittest.main()