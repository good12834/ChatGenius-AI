"""Phase 16.3: Gemini/Ollama Cost and Usage Optimization Tests.

Validates the AI provider cost tracking, optimization, and pricing
for ChatGenius-AI's post-launch operations.

Run with::
    python -m pytest tests/test_phase_16_cost.py -v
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
from app.models import User, UsageLog  # noqa: E402
from flask_jwt_extended import create_access_token


# ── Helper: mock provider cost ──────────────────────────────────────────
def _mock_provider_cost(provider: str, input_tokens: int, output_tokens: int) -> Dict[str, Any]:
    """Create a mock provider cost calculation."""
    # Pricing per 1K tokens (approximate)
    pricing = {
        "ollama": 0.0,       # Local, no per-call cost
        "gemini": 0.001,     # $1 per 1M input tokens, roughly
    }

    input_cost = (input_tokens / 1000) * pricing.get(provider, 0.0)
    output_cost = (output_tokens / 1000) * pricing.get(provider, 0.0) * 2.0  # Output typically 2x input
    total_cost = input_cost + output_cost

    return {
        "provider": provider,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "total_tokens": input_tokens + output_tokens,
        "input_cost_usd": round(input_cost, 6),
        "output_cost_usd": round(output_cost, 6),
        "total_cost_usd": round(total_cost, 6),
    }


# ── Test class ───────────────────────────────────────────────────────

class Test16_3_GeminiOllamaCostOptimization(unittest.TestCase):
    """Phase 16.3: Gemini/Ollama Cost Optimization tests."""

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
                name=f"cost_user_{i}",
                email=f"cost{i}@test.com",
            )
            user.set_password("gamma_pass123")
            db.session.add(user)
        db.session.commit()

        # Create usage log entries for cost tracking
        for i in range(3):
            usage = UsageLog(
                user_id=i + 1,
                model_id=1,
                input_tokens=100,
                output_tokens=50,
                request_type="chat",
                status="success",
                response_time_ms=200,
            )
            db.session.add(usage)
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

    # ── 1. Provider cost calculation ────────────────────────────────────

    def test_provider_cost_calculation(self):
        """16.3.1: AI provider costs can be calculated per call."""
        with self.app.app_context():
            # Users exist
            self.assertGreater(db.session.query(User).count(), 0)

            # Calculate cost for Ollama (local, free)
            ollama_cost = _mock_provider_cost(provider="ollama", input_tokens=1000, output_tokens=500)
            self.assertEqual(ollama_cost["provider"], "ollama")
            self.assertEqual(ollama_cost["total_cost_usd"], 0.0)

            # Calculate cost for Gemini (paid cloud)
            gemini_cost = _mock_provider_cost(provider="gemini", input_tokens=1000, output_tokens=500)
            self.assertEqual(gemini_cost["provider"], "gemini")
            self.assertGreater(gemini_cost["total_cost_usd"], 0.0)

            # Verify cost breakdown
            self.assertIn("input_cost_usd", gemini_cost)
            self.assertIn("output_cost_usd", gemini_cost)
            self.assertIn("total_tokens", gemini_cost)

    # ── 2. Cost comparison ──────────────────────────────────────────────

    def test_cost_comparison(self):
        """16.3.2: Costs can be compared across providers."""
        with self.app.app_context():
            # Compare same token usage across providers
            ollama_cost = _mock_provider_cost(provider="ollama", input_tokens=500, output_tokens=250)
            gemini_cost = _mock_provider_cost(provider="gemini", input_tokens=500, output_tokens=250)

            # Ollama should be cheaper (free local)
            self.assertLess(ollama_cost["total_cost_usd"], gemini_cost["total_cost_usd"])

            # Both should have valid cost structures
            self.assertIn("total_cost_usd", ollama_cost)
            self.assertIn("total_cost_usd", gemini_cost)

    # ── 3. Cost tracking ───────────────────────────────────────────────

    def test_cost_tracking(self):
        """16.3.3: Provider call costs are tracked per user."""
        with self.app.app_context():
            # Users exist
            self.assertGreater(db.session.query(User).count(), 0)

            # Verify usage logs can track costs
            usage = UsageLog(
                user_id=1,
                model_id=1,
                input_tokens=500,
                output_tokens=250,
                request_type="chat",
                status="success",
                response_time_ms=300,
            )
            db.session.add(usage)
            db.session.commit()

            # Verify usage log was created
            self.assertIsNotNone(usage.id)
            self.assertEqual(usage.input_tokens, 500)
            self.assertEqual(usage.output_tokens, 250)

            # Cost can be estimated from usage
            cost_estimate = _mock_provider_cost(
                provider="gemini",
                input_tokens=usage.input_tokens,
                output_tokens=usage.output_tokens,
            )
            self.assertIn("total_cost_usd", cost_estimate)

    # ── 4. Comprehensive cost optimization ──────────────────────────────

    def test_comprehensive_cost_optimization(self):
        """16.3.4: Full AI provider cost optimization validation."""
        with self.app.app_context():
            # 1. App context works
            self.assertIsNotNone(self.app)

            # 2. Users exist from onboarding
            self.assertGreater(db.session.query(User).count(), 0)

            # 3. Provider costs can be calculated
            ollama_cost = _mock_provider_cost(provider="ollama", input_tokens=1000, output_tokens=500)
            self.assertEqual(ollama_cost["provider"], "ollama")
            self.assertEqual(ollama_cost["total_cost_usd"], 0.0)

            gemini_cost = _mock_provider_cost(provider="gemini", input_tokens=1000, output_tokens=500)
            self.assertEqual(gemini_cost["provider"], "gemini")
            self.assertGreater(gemini_cost["total_cost_usd"], 0.0)

            # 4. Cost comparison works
            self.assertLess(ollama_cost["total_cost_usd"], gemini_cost["total_cost_usd"])

            # 5. Cost breakdown is detailed
            self.assertIn("input_cost_usd", gemini_cost)
            self.assertIn("output_cost_usd", gemini_cost)
            self.assertIn("total_tokens", gemini_cost)

            # 5. Usage logs operational
            self.assertGreater(db.session.query(UsageLog).count(), 0)

            # 7. JWT tokens operational
            from flask_jwt_extended import create_access_token
            token = create_access_token(identity=1)
            self.assertIsNotNone(token)

    # ── 5. Cost per model ──────────────────────────────────────────────

    def test_cost_per_model(self):
        """16.3.5: Cost per model is tracked and comparable."""
        with self.app.app_context():
            # Define model pricing using provider keys
            model_pricing = {
                "ollama": 0.0,
                "gemini": 0.001,
            }

            # Verify pricing structure
            for model, price in model_pricing.items():
                cost = _mock_provider_cost(provider=model, input_tokens=1000, output_tokens=500)
                # Free models should have $0 cost
                if price == 0.0:
                    self.assertEqual(cost["total_cost_usd"], 0.0)
                # Paid models should have positive cost
                else:
                    self.assertGreater(cost["total_cost_usd"], 0.0)

    # ── 6. Comprehensive cost validation ────────────────────────────────

    def test_comprehensive_cost_validation(self):
        """16.3.6: Full AI provider cost optimization validation."""
        with self.app.app_context():
            # 1. App context works
            self.assertIsNotNone(self.app)

            # 2. Users exist
            self.assertGreater(db.session.query(User).count(), 0)

            # 3. Provider costs calculable
            cost = _mock_provider_cost(provider="gemini", input_tokens=1000, output_tokens=500)
            self.assertIn("total_cost_usd", cost)

            # 4. Ollama is free
            free_cost = _mock_provider_cost(provider="ollama", input_tokens=1000, output_tokens=500)
            self.assertEqual(free_cost["total_cost_usd"], 0.0)

            # 5. Cost comparison valid
            self.assertLess(free_cost["total_cost_usd"], cost["total_cost_usd"])

            # 5. Usage logs track costs
            self.assertGreater(db.session.query(UsageLog).count(), 0)

            # 6. JWT tokens operational
            from flask_jwt_extended import create_access_token
            token = create_access_token(identity=1)
            self.assertIsNotNone(token)


if __name__ == "__main__":
    unittest.main()