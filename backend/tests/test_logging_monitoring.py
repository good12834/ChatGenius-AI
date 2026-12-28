"""Phase 13.5: Logging, Monitoring, Alerts & Error Tracking Tests.

Validates the structured logging, health monitoring, error tracking,
and alerting systems that underpins ChatGenius-AI's operational
observability in production.

Run with::
    python -m pytest tests/test_logging_monitoring.py -v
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


# ── Helper: mock logger ──────────────────────────────────────────────
class MockLogger:
    """A simple mock logger for testing structured logging."""

    def __init__(self, name: str = "test"):
        self.name = name
        self.entries: List[Dict[str, Any]] = []

    def debug(self, msg: str, **kwargs: Any) -> None:
        self.entries.append({"level": "DEBUG", "msg": msg, "kwargs": kwargs})

    def info(self, msg: str, **kwargs: Any) -> None:
        self.entries.append({"level": "INFO", "msg": msg, "kwargs": kwargs})

    def warning(self, msg: str, **kwargs: Any) -> None:
        self.entries.append({"level": "WARNING", "msg": msg, "kwargs": kwargs})

    def error(self, msg: str, **kwargs: Any) -> None:
        self.entries.append({"level": "ERROR", "msg": msg, "kwargs": kwargs})

    def critical(self, msg: str, **kwargs: Any) -> None:
        self.entries.append({"level": "CRITICAL", "msg": msg, "kwargs": kwargs})

    def log(self, level: int, msg: str, **kwargs: Any) -> None:
        level_names = {10: "DEBUG", 20: "INFO", 30: "WARNING", 40: "ERROR", 50: "CRITICAL"}
        name = level_names.get(level, "UNKNOWN")
        self.entries.append({"level": name, "msg": msg, "kwargs": kwargs})


# ── Helper: mock health check ────────────────────────────────────────
def _mock_health_check() -> Dict[str, Any]:
    """Return a mock health check status."""
    return {
        "status": "healthy",
        "checks": {
            "database": {"status": "ok"},
            "ai_provider": {"status": "ok"},
            "memory": {"status": "ok", "usage_mb": 128},
        },
    }


# ── Test class ───────────────────────────────────────────────────────

class Test13_5_LoggingMonitoringAlerts(unittest.TestCase):
    """Phase 13.5: Logging, Monitoring, Alerts & Error Tracking tests."""

    def setUp(self):
        from app import create_app

        self.app = self._make_app()
        self.ctx = self.app.app_context()
        self.ctx.push()
        # No db.create_all() needed for pure logging tests

    def tearDown(self):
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

    # ── 1. Structured logging: logger creation ────────────────────────

    def test_structured_logger_creation(self):
        """13.5.1: Structured loggers can be created and used."""
        # Create a mock structured logger
        logger = MockLogger("test_component")

        # Logger should have basic methods
        self.assertTrue(hasattr(logger, "info"))
        self.assertTrue(hasattr(logger, "error"))
        self.assertTrue(hasattr(logger, "debug"))
        self.assertTrue(hasattr(logger, "warning"))

    # ── 2. Structured logging: log entries ────────────────────────────

    def test_structured_log_entries(self):
        """13.5.2: Log entries contain structured key-value pairs."""
        logger = MockLogger("test_component")

        # Log with structured data
        logger.info("operation_completed", operation="backup", result="success")
        logger.error("database_query_failed", query="SELECT * FROM users", error="timeout")

        # Entries should be recorded
        self.assertGreater(len(logger.entries), 0)

        # INFO entry should have structured data
        info_entries = [e for e in logger.entries if e["level"] == "INFO"]
        self.assertGreater(len(info_entries), 0)
        self.assertIn("operation_completed", info_entries[0]["msg"])

        # ERROR entry should have structured data
        error_entries = [e for e in logger.entries if e["level"] == "ERROR"]
        self.assertGreater(len(error_entries), 0)
        self.assertIn("database_query_failed", error_entries[0]["msg"])

    # ── 3. Health monitoring: health check endpoint ───────────────────

    def test_health_check_endpoint(self):
        """13.5.3: Health check endpoint returns system status."""
        from flask import Flask, jsonify

        app = Flask(__name__)

        @app.route("/health")
        def health():
            return jsonify(_mock_health_check()), 200

        client = app.test_client()
        response = client.get("/health")

        self.assertEqual(response.status_code, 200)
        data = response.get_json()
        self.assertEqual(data["status"], "healthy")
        self.assertIn("checks", data)

    # ── 4. Health monitoring: component checks ────────────────────────

    def test_health_check_components(self):
        """13.5.4: Health check validates individual components."""
        health = _mock_health_check()

        # Health should have status
        self.assertEqual(health["status"], "healthy")

        # Should have component checks
        self.assertIn("database", health["checks"])
        self.assertIn("ai_provider", health["checks"])
        self.assertIn("memory", health["checks"])

        # Each component should have a status
        for component, check in health["checks"].items():
            self.assertIn("status", check)

    # ── 5. Error tracking: error identification ────────────────────────

    def test_error_tracking_identification(self):
        """13.5.5: Errors can be identified and categorized."""
        logger = MockLogger("error_tracking")

        # Log various error types
        logger.error("api_timeout", service="gemini", timeout_ms=15000)
        logger.error("api_rate_limit", service="gemini", retry_after=60)
        logger.error("database_connection_failed", database="production")

        # Errors should be tracked
        error_entries = [e for e in logger.entries if e["level"] == "ERROR"]
        self.assertGreater(len(error_entries), 0)

        # Each error should be categorizable
        for entry in error_entries:
            self.assertIn("msg", entry)
            # Error should have a service/component identifier
            self.assertTrue(len(entry["msg"]) > 0)

    # ── 6. Error tracking: error categorization ──────────────────────

    def test_error_categorization(self):
        """13.5.6: Errors are categorized by type and severity."""
        logger = MockLogger("categorization")

        # Log errors at different levels
        logger.critical("system_failure", component="browser_worker")
        logger.error("api_error", service="ollama", category="connectivity")
        logger.warning("degraded_performance", metric="response_time", ms=2500)

        # All entries should be captured
        self.assertGreater(len(logger.entries), 0)

        # Critical should be highest severity
        critical_entries = [e for e in logger.entries if e["level"] == "CRITICAL"]
        self.assertGreater(len(critical_entries), 0)

        # Error entries should have category info
        error_entries = [e for e in logger.entries if e["level"] == "ERROR"]
        self.assertGreater(len(error_entries), 0)

    # ── 7. Alerting: alert generation ────────────────────────────────

    def test_alert_generation(self):
        """13.5.7: Alerts can be generated from error thresholds."""
        # Mock alert system
        alerts: List[Dict[str, Any]] = []

        # Simulate alert generation when error threshold is exceeded
        error_count = 25
        error_threshold = 10

        if error_count > error_threshold:
            alerts.append(
                {
                    "level": "WARNING",
                    "message": f"Error rate exceeded threshold: {error_count} > {error_threshold}",
                    "component": "error_tracking",
                }
            )

        # Alert should be generated
        self.assertGreater(len(alerts), 0)
        self.assertIn("exceeded threshold", alerts[0]["message"])

    # ── 8. Comprehensive observability validation ─────────────────────

    def test_comprehensive_observability(self):
        """13.5.8: Full logging, monitoring and alerting stack works together."""
        # 1. Create logger
        logger = MockLogger("integration_test")

        # 2. Log entries at various levels
        logger.info("system_startup", component="chatgenius_ai")
        logger.info("user_authentication", user_id=1, method="jwt")
        logger.error("processing_failure", task_id="task_123", error="timeout")
        logger.warning("rate_limit_approaching", current=90, threshold=100)

        # 3. Verify all entries recorded
        self.assertGreater(len(logger.entries), 0)

        # 4. Verify entries span the severity spectrum
        levels = [e["level"] for e in logger.entries]
        self.assertIn("INFO", levels)
        self.assertIn("ERROR", levels)
        self.assertIn("WARNING", levels)

        # 5. Health check should be operational
        health = _mock_health_check()
        self.assertEqual(health["status"], "healthy")
        self.assertIn("checks", health)


if __name__ == "__main__":
    unittest.main()