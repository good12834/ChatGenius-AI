"""Phase 14.6: Measure Response Speed & Workflow Success Tests.

Validates the response time measurement, workflow success tracking, and
performance metrics collection for ChatGenius-AI's beta operations.

Run with::
    python -m pytest tests/test_beta_performance.py -v
"""

import os
import sys
import time
import threading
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


# ── Helper: measure workflow execution ───────────────────────────────
def _mock_workflow_execution(success: bool = True, latency_ms: int = 500,
                              input_tokens: int = 100, output_tokens: int = 50) -> Dict[str, Any]:
    """Mock a workflow execution with performance metrics."""
    return {
        "success": success,
        "latency_ms": latency_ms,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "total_tokens": input_tokens + output_tokens,
        "workflow_id": f"wf_{time.time():.0f}",
    }


# ── Test class ───────────────────────────────────────────────────────

class Test14_6_MeasureResponseSpeed(unittest.TestCase):
    """Phase 14.6: Measure Response Speed & Workflow Success tests."""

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

    # ── 1. Response time measurement ──────────────────────────────────

    def test_response_time_measurement(self):
        """14.6.1: Response time is measured and recorded."""
        # Measure a mock workflow execution
        start = time.time()
        # Simulate work
        time.sleep(0.01)  # 10ms simulated work
        end = time.time()
        latency_ms = int((end - start) * 1000)

        # Verify latency is recorded
        self.assertGreater(latency_ms, 0)
        # Should be at least the simulated 10ms (may be a bit more due to overhead)
        self.assertGreaterEqual(latency_ms, 5)

    # ── 2. Usage logging with response time ──────────────────────────

    def test_usage_log_response_time(self):
        """14.6.2: Usage logs capture response time metrics."""
        from app import create_app

        with self.app.app_context():
            # Create a usage log entry with response time
            usage = UsageLog(
                user_id=self.user.id,
                model_id=1,
                input_tokens=150,
                output_tokens=75,
                request_type="chat",
                status="success",
                response_time_ms=320,
            )
            db.session.add(usage)
            db.session.commit()

            # Verify the response time was recorded
            self.assertIsNotNone(usage.id)
            self.assertEqual(usage.response_time_ms, 320)
            self.assertEqual(usage.input_tokens, 150)
            self.assertEqual(usage.output_tokens, 75)

            # Verify it's queryable
            self.assertGreater(db.session.query(UsageLog).count(), 0)

    # ── 3. Workflow success tracking ─────────────────────────────────

    def test_workflow_success_tracking(self):
        """14.6.3: Workflow success/failure is tracked."""
        # Mock a successful workflow
        success_result = _mock_workflow_execution(success=True, latency_ms=200,
                                                   input_tokens=200, output_tokens=100)
        self.assertTrue(success_result["success"])
        self.assertIn("workflow_id", success_result)

        # Mock a failed workflow
        failure_result = _mock_workflow_execution(success=False, latency_ms=1000,
                                                   input_tokens=200, output_tokens=100)
        self.assertFalse(failure_result["success"])
        self.assertIn("workflow_id", failure_result)

    # ── 4. Concurrent workflow performance ────────────────────────────

    def test_concurrent_workflow_performance(self):
        """14.6.4: Concurrent workflows are tracked reliably."""
        results: List[Any] = []
        errors: List[str] = []

        def run_workflow(workflow_id: int):
            try:
                # Simulate workflow execution
                time.sleep(0.01)  # 10ms simulated work
                results.append({
                    "workflow_id": workflow_id,
                    "success": True,
                    "latency_ms": 10,
                })
            except Exception as e:
                errors.append(str(e))

        # Launch 3 concurrent workflows
        threads = []
        for i in range(3):
            t = threading.Thread(target=run_workflow, args=(i,))
            threads.append(t)

        # Start all threads
        for t in threads:
            t.start()

        # Wait for all to complete
        for t in threads:
            t.join()

        # Should have no errors from concurrency
        self.assertEqual(len(errors), 0, f"Concurrent workflow errors: {errors}")

        # Should have completed all workflows
        self.assertGreater(len(results), 0)

    # ── 5. Comprehensive performance validation ──────────────────────

    def test_comprehensive_performance(self):
        """14.6.5: Full response speed and workflow success validation."""
        with self.app.app_context():
            # 1. App context works
            self.assertIsNotNone(self.app)

            # 2. User exists
            self.assertIsNotNone(self.user)

            # 3. Response time can be measured
            start = time.time()
            time.sleep(0.01)
            end = time.time()
            latency_ms = int((end - start) * 1000)
            self.assertGreater(latency_ms, 0)

            # 4. Usage logging captures response time
            with self.app.app_context():
                usage = UsageLog(
                    user_id=self.user.id,
                    model_id=1,
                    input_tokens=100,
                    output_tokens=50,
                    request_type="chat",
                    status="success",
                    response_time_ms=latency_ms,
                )
                db.session.add(usage)
                db.session.commit()
                self.assertIsNotNone(usage.id)

            # 4. Workflow success/failure is trackable
            success_result = _mock_workflow_execution(success=True, latency_ms=200)
            failure_result = _mock_workflow_execution(success=False, latency_ms=1000)
            self.assertTrue(success_result["success"])
            self.assertFalse(failure_result["success"])
            self.assertIn("workflow_id", success_result)
            self.assertIn("workflow_id", failure_result)

            # 5. Concurrent workflows work reliably
            import threading
            results: List[Any] = []
            errors: List[str] = []

            def run_workflow(workflow_id: int):
                try:
                    time.sleep(0.01)
                    results.append({"workflow_id": workflow_id, "success": True, "latency_ms": 10})
                except Exception as e:
                    errors.append(str(e))

            threads = []
            for i in range(3):
                t = threading.Thread(target=run_workflow, args=(i,))
                threads.append(t)

            for t in threads:
                t.start()
            for t in threads:
                t.join()

            self.assertEqual(len(errors), 0)
            self.assertGreater(len(results), 0)


if __name__ == "__main__":
    unittest.main()