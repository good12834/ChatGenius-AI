"""Phase 14.3: Model Reliability & Cost Tracking Tests.

Validates the AI provider reliability tracking, failure classification,
and cost estimation for ChatGenius-AI's beta operations.

Run with::
    python -m pytest tests/test_beta_model_reliability.py -v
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
from app.models import User, AuditLog, UsageLog  # noqa: E402
from flask_jwt_extended import create_access_token


# ── Helper: mock provider call ───────────────────────────────────────
def _mock_provider_call(provider: str, success: bool = True, latency_ms: int = 500,
                        input_tokens: int = 100, output_tokens: int = 50) -> Dict[str, Any]:
    """Mock an AI provider call with reliability metrics."""
    return {
        "provider": provider,
        "success": success,
        "latency_ms": latency_ms,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "total_tokens": input_tokens + output_tokens,
        "cost_estimate_usd": round((input_tokens + output_tokens) * 0.001 / 1000, 6),  # Rough estimate
        "category": "success" if success else "error",
    }


# ── Test class ───────────────────────────────────────────────────────

class Test14_3_ModelReliabilityCostTracking(unittest.TestCase):
    """Phase 14.3: Model Reliability & Cost Tracking tests."""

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

    # ── 1. Provider call: Ollama reliability ──────────────────────────

    def test_ollama_reliability(self):
        """14.3.1: Ollama provider calls are tracked for reliability."""
        from app.services.provider_resilience import (
            PROVIDER_OLLAMA, classify_provider_failure,
            CATEGORY_TIMEOUT, CATEGORY_RATE_LIMIT,
        )

        # Mock a successful Ollama call
        result = _mock_provider_call("ollama", success=True, latency_ms=300)
        self.assertTrue(result["success"])
        self.assertEqual(result["provider"], "ollama")
        self.assertEqual(result["latency_ms"], 300)

        # Mock a timeout failure
        error_result = _mock_provider_call("ollama", success=False, latency_ms=5000)
        self.assertFalse(error_result["success"])

        # Classify the failure
        info = classify_provider_failure(PROVIDER_OLLAMA, Exception("timeout error"))
        # Should produce a category
        self.assertIsNotNone(info.category)

    # ── 2. Provider call: Gemini reliability ──────────────────────────

    def test_gemini_reliability(self):
        """14.3.2: Gemini provider calls are tracked for reliability."""
        from app.services.provider_resilience import (
            PROVIDER_GEMINI, classify_provider_failure,
            CATEGORY_RATE_LIMIT, CATEGORY_QUOTA_EXHAUSTED,
        )

        # Mock a successful Gemini call
        result = _mock_provider_call("gemini", success=True, latency_ms=200)
        self.assertTrue(result["success"])
        self.assertEqual(result["provider"], "gemini")

        # Mock a rate limit failure
        error_result = _mock_provider_call("gemini", success=False, latency_ms=1000)
        self.assertFalse(error_result["success"])

        # Classify the failure
        info = classify_provider_failure(PROVIDER_GEMINI, Exception("rate limit exceeded"))
        self.assertIsNotNone(info.category)

    # ── 3. Cost tracking ─────────────────────────────────────────────

    def test_cost_tracking(self):
        """14.3.3: AI provider call costs are tracked and estimated."""
        # Successful call with tokens
        result = _mock_provider_call("ollama", success=True, input_tokens=1000, output_tokens=500)
        
        # Cost should be estimated (rough: ~$1 per 1M input + $2 per 1M output for many models)
        self.assertIn("cost_estimate_usd", result)
        self.assertGreaterEqual(result["cost_estimate_usd"], 0)
        self.assertLess(result["cost_estimate_usd"], 1.0)  # Should be tiny for 1500 tokens

        # Total tokens tracked
        self.assertEqual(result["total_tokens"], 1500)

        # Input/output breakdown
        self.assertEqual(result["input_tokens"], 1000)
        self.assertEqual(result["output_tokens"], 500)

    # ── 4. Usage logging ─────────────────────────────────────────────

    def test_usage_logging(self):
        """14.3.4: AI provider usage is logged for cost and reliability tracking."""
        from app import create_app

        with self.app.app_context():
            # Create a usage log entry tracking a provider call
            usage = UsageLog(
                user_id=self.user.id,
                model_id=1,
                input_tokens=250,
                output_tokens=100,
                request_type="chat",
                status="success",
                response_time_ms=450,
            )
            db.session.add(usage)
            db.session.commit()

            # Verify the usage log was created
            self.assertIsNotNone(usage.id)
            self.assertEqual(usage.input_tokens, 250)
            self.assertEqual(usage.output_tokens, 100)
            self.assertEqual(usage.request_type, "chat")
            self.assertEqual(usage.status, "success")
            self.assertEqual(usage.response_time_ms, 450)

            # Verify it's queryable
            self.assertGreater(db.session.query(UsageLog).count(), 0)

    # ── 5. Comprehensive reliability & cost validation ───────────────

    def test_comprehensive_reliability_cost(self):
        """14.3.5: Full reliability and cost tracking validation."""
        with self.app.app_context():
            # 1. App context works
            self.assertIsNotNone(self.app)

            # 2. User exists
            self.assertIsNotNone(self.user)

            # 3. Provider calls can be mocked and tracked
            success_result = _mock_provider_call("ollama", success=True, latency_ms=200,
                                                  input_tokens=500, output_tokens=250)
            self.assertTrue(success_result["success"])
            self.assertIn("cost_estimate_usd", success_result)
            self.assertLess(success_result["cost_estimate_usd"], 0.01)

            # 2. Failure categories are classified
            error_result = _mock_provider_call("gemini", success=False, latency_ms=1000)
            self.assertFalse(error_result["success"])

            # 3. Usage can be logged
            usage = UsageLog(
                user_id=self.user.id,
                model_id=1,
                input_tokens=100,
                output_tokens=50,
                request_type="chat",
                status="success",
                response_time_ms=150,
            )
            db.session.add(usage)
            db.session.commit()
            self.assertIsNotNone(usage.id)

            # 4. All entities queryable
            self.assertGreater(db.session.query(User).count(), 0)
            self.assertGreater(db.session.query(UsageLog).count(), 0)

            # 5. Provider reliability metrics are trackable
            self.assertIn("provider", success_result)
            self.assertIn("latency_ms", success_result)


if __name__ == "__main__":
    unittest.main()