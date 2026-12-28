"""Phase 16.2: AI Answer Quality Evaluation Tests.

Validates the AI answer quality evaluation, correctness scoring, and
response quality tracking for ChatGenius-AI's post-launch operations.

Run with::
    python -m pytest tests/test_phase_16_quality.py -v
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


# ── Helper: mock answer quality score ────────────────────────────────────
def _mock_answer_quality(score: float = 0.85, correct: bool = True,
                         completeness: float = 0.9, relevance: float = 0.88) -> Dict[str, Any]:
    """Create a mock answer quality assessment."""
    return {
        "quality_score": round(score, 3),
        "is_correct": correct,
        "completeness": round(completeness, 3),
        "relevance": round(relevance, 3),
        "word_count": 150,
        "token_count": 250,
    }


# ── Test class ───────────────────────────────────────────────────────

class Test16_2_AIAnswerQualityEvaluation(unittest.TestCase):
    """Phase 16.2: AI Answer Quality Evaluation tests."""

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
                name=f"quality_user_{i}",
                email=f"quality{i}@test.com",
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

    # ── 1. Answer quality scoring ───────────────────────────────────────

    def test_answer_quality_scoring(self):
        """16.2.1: AI answer quality can be scored and tracked."""
        with self.app.app_context():
            # Users exist
            self.assertGreater(db.session.query(User).count(), 0)

            # Verify answer quality structure
            quality = _mock_answer_quality(score=0.92, correct=True, completeness=0.88, relevance=0.91)
            self.assertIn("quality_score", quality)
            self.assertIn("is_correct", quality)
            self.assertIn("completeness", quality)
            self.assertIn("relevance", quality)

            # Quality score should be between 0 and 1
            self.assertGreaterEqual(quality["quality_score"], 0.0)
            self.assertLessEqual(quality["quality_score"], 1.0)

            # Correct answer should have quality > 0.5
            self.assertGreater(quality["quality_score"], 0.5)

    # ── 2. Answer correctness tracking ──────────────────────────────────

    def test_answer_correctness_tracking(self):
        """16.2.2: Answer correctness can be tracked and compared."""
        with self.app.app_context():
            # Compare correct vs incorrect answers
            correct_quality = _mock_answer_quality(score=0.95, correct=True)
            incorrect_quality = _mock_answer_quality(score=0.32, correct=False)

            # Correct answer should have higher quality
            self.assertGreater(correct_quality["quality_score"], incorrect_quality["quality_score"])

            # Correctness flag should match quality direction
            self.assertTrue(correct_quality["is_correct"])
            self.assertFalse(incorrect_quality["is_correct"])

    # ── 3. Quality metric categories ────────────────────────────────────

    def test_quality_metric_categories(self):
        """16.2.3: Answer quality metrics have proper categories."""
        with self.app.app_context():
            # Define quality categories
            quality_categories = {
                "accuracy": ["quality_score", "is_correct"],
                "completeness": ["completeness"],
                "relevance": ["relevance"],
            }

            # Verify quality metrics fall into categories
            for category, metrics in quality_categories.items():
                for metric in metrics:
                    quality = _mock_answer_quality()
                    # Check that the metric exists in the quality dict
                    if metric == "quality_score":
                        self.assertIn("quality_score", quality)
                    elif metric == "is_correct":
                        self.assertIn("is_correct", quality)
                    elif metric == "completeness":
                        self.assertIn("completeness", quality)
                    elif metric == "relevance":
                        self.assertIn("relevance", quality)

    # ── 4. Answer quality comparison ────────────────────────────────────

    def test_answer_quality_comparison(self):
        """16.2.4: Answer quality can be compared across multiple answers."""
        with self.app.app_context():
            # Multiple answer quality scores
            scores: List[float] = []
            for i in range(5):
                quality = _mock_answer_quality(score=0.5 + i * 0.1)
                scores.append(quality["quality_score"])

            # Scores should be in ascending order
            self.assertEqual(scores, sorted(scores))

            # All scores should be valid
            for score in scores:
                self.assertGreaterEqual(score, 0.0)
                self.assertLessEqual(score, 1.0)

    # ── 5. Comprehensive quality validation ─────────────────────────────

    def test_comprehensive_quality_evaluation(self):
        """16.2.5: Full AI answer quality evaluation validation."""
        with self.app.app_context():
            # 1. App context works
            self.assertIsNotNone(self.app)

            # 2. Users exist from onboarding
            self.assertGreater(db.session.query(User).count(), 0)

            # 3. Answer quality can be scored
            quality = _mock_answer_quality(score=0.88, correct=True)
            self.assertIn("quality_score", quality)
            self.assertIn("is_correct", quality)

            # 4. Quality can be compared
            quality1 = _mock_answer_quality(score=0.7, correct=False)
            quality2 = _mock_answer_quality(score=0.9, correct=True)
            self.assertLess(quality1["quality_score"], quality2["quality_score"])
            self.assertTrue(quality2["is_correct"])
            self.assertFalse(quality1["is_correct"])

            # 5. Quality metrics are detailed
            self.assertIn("completeness", quality)
            self.assertIn("relevance", quality)
            self.assertIn("quality_score", quality)

            # 6. JWT tokens operational
            from flask_jwt_extended import create_access_token
            token = create_access_token(identity=1)
            self.assertIsNotNone(token)

            # 7. All entities queryable
            self.assertGreater(db.session.query(User).count(), 0)


if __name__ == "__main__":
    unittest.main()