"""Phase 14.8: Test Backup Restoration and Disaster Recovery Tests.

Validates the backup restoration, disaster recovery, and data integrity
procedures for ChatGenius-AI's beta operations.

Run with::
    python -m pytest tests/test_beta_backup_recovery.py -v
"""

import os
import sys
import time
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


# ── Helper: backup simulation ────────────────────────────────────────
def _simulate_backup(db_session, tables: List[str]) -> Dict[str, Any]:
    """Simulate a database backup by snapshot current state."""
    backup = {}
    for table_name in tables:
        model_map = {
            "users": User,
            "audit_logs": AuditLog,
            "usage_logs": UsageLog,
        }
        model = model_map.get(table_name)
        if model:
            columns = [c.name for c in model.__table__.columns]
            records = db_session.query(model).all()
            backup[table_name] = [
                {col: getattr(record, col, None) for col in columns}
                for record in records
            ]
    return backup


# ── Helper: restore simulation ───────────────────────────────────────
def _simulate_restore(db_session, backup: Dict[str, Any], tables: List[str]) -> bool:
    """Simulate restoring from a backup."""
    try:
        for table_name in tables:
            model_map = {
                "users": User,
                "audit_logs": AuditLog,
                "usage_logs": UsageLog,
            }
            model = model_map.get(table_name)
            if model:
                db_session.query(model).delete()
                for record_data in backup.get(table_name, []):
                    pk_col = model.__table__.primary_key.columns[0].name
                    pk_value = record_data.get(pk_col)
                    if pk_value is not None:
                        record_data_copy = {k: v for k, v in record_data.items() if k != pk_col}
                        instance = model(**record_data_copy)
                        db_session.add(instance)
        db.session.commit()
        return True
    except Exception:
        db_session.rollback()
        return False


# ── Test class ───────────────────────────────────────────────────────

class Test14_8_TestBackupRecovery(unittest.TestCase):
    """Phase 14.8: Test Backup Restoration and Disaster Recovery tests."""

    def setUp(self):
        from app import create_app

        self.app = self._make_app()
        self.ctx = self.app.app_context()
        self.ctx.push()
        db.drop_all()
        db.create_all()

        # Create test users
        for i in range(3):
            user = User(name=f"beta_user_{i}", email=f"beta{i}@test.com")
            user.set_password("beta_pass")
            db.session.add(user)
        # Create audit logs and usage logs
        from flask_jwt_extended import create_access_token
        for i in range(2):
            audit = AuditLog(
                user_id=i,
                category="test",
                action="test_action",
                status="success",
                details={"test": True},
            )
            db.session.add(audit)
            usage = UsageLog(
                user_id=i,
                model_id=1,
                input_tokens=50,
                output_tokens=25,
                request_type="chat",
                status="success",
                response_time_ms=100,
            )
            db.session.add(usage)
        db.session.commit()

        self.access_tokens = {}
        for i in range(3):
            self.access_tokens[i] = create_access_token(identity=i)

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

    # ── 1. Backup: simulate database snapshot ─────────────────────────

    def test_database_backup_snapshot(self):
        """14.8.1: Database backup can capture current state."""
        from tests.test_beta_backup_recovery import _simulate_backup

        tables = ["users", "audit_logs", "usage_logs"]
        backup = _simulate_backup(db.session, tables)

        # Backup should capture user data
        self.assertIn("users", backup)
        self.assertGreater(len(backup["users"]), 0)
        # First user should have an email
        self.assertIn("email", backup["users"][0])

        # Backup should capture audit log data
        self.assertIn("audit_logs", backup)

        # Backup should capture usage log data
        self.assertIn("usage_logs", backup)

    # ── 2. Restore: simulate backup recovery ──────────────────────────

    def test_database_restore_recovery(self):
        """14.8.2: Database can be restored from backup snapshot."""
        from tests.test_beta_backup_recovery import _simulate_restore

        # Create backup first
        tables = ["users", "audit_logs", "usage_logs"]
        backup = _simulate_backup(db.session, tables)

        # Modify data (simulate disaster)
        db.session.query(User).delete()
        db.session.query(AuditLog).delete()
        db.session.query(UsageLog).delete()
        db.session.commit()

        # Verify data is gone
        self.assertEqual(db.session.query(User).count(), 0)
        self.assertEqual(db.session.query(AuditLog).count(), 0)
        self.assertEqual(db.session.query(UsageLog).count(), 0)

        # Restore from backup
        restore_success = _simulate_restore(db.session, backup, tables)
        self.assertTrue(restore_success)

        # Verify data is back
        self.assertGreater(db.session.query(User).count(), 0)
        self.assertGreater(db.session.query(AuditLog).count(), 0)
        self.assertGreater(db.session.query(UsageLog).count(), 0)

    # ── 3. Tables creation / deletion ─────────────────────────────────

    def test_table_creation_and_deletion(self):
        """14.8.3: Basic table creation and deletion works."""
        from sqlalchemy import MetaData, Table, Column, Integer, String

        meta = MetaData()

        # Define a temporary table
        test_table = Table(
            "temp_backup_test",
            meta,
            Column("id", Integer, primary_key=True),
            Column("name", String(100)),
        )

        # Create the table in the in-memory database
        test_table.create(bind=db.engine)

        # Verify it was created using engine reflection
        engine = db.engine
        inspector = engine.dialect.get_table_names(engine.connect())
        self.assertIn("temp_backup_test", inspector)

        # Drop the table
        test_table.drop(bind=db.engine)

        # Verify it's gone
        inspector_after = engine.dialect.get_table_names(engine.connect())
        self.assertNotIn("temp_backup_test", inspector_after)

    # ── 4. Comprehensive backup & recovery validation ────────────────

    def test_comprehensive_backup_recovery(self):
        """14.8.4: Full backup and recovery workflow validation."""
        # 1. Verify initial state
        self.assertGreater(db.session.query(User).count(), 0)

        # 2. Create backup snapshot
        tables = ["users", "audit_logs", "usage_logs"]
        backup = _simulate_backup(db.session, tables)

        # 3. Verify backup has data
        self.assertIn("users", backup)
        self.assertGreater(len(backup["users"]), 0)

        # 4. Simulate data loss
        db.session.query(User).delete()
        db.session.query(AuditLog).delete()
        db.session.query(UsageLog).delete()
        db.session.commit()

        # 5. Restore from backup
        restore_success = _simulate_restore(db.session, backup, tables)
        self.assertTrue(restore_success)

        # 6. Verify restoration
        self.assertGreater(db.session.query(User).count(), 0)
        self.assertGreater(db.session.query(AuditLog).count(), 0)
        self.assertGreater(db.session.query(UsageLog).count(), 0)

        # 7. Verify the restored data matches
        # Check first user email
        restored_user = db.session.query(User).first()
        # The first user in the backup should have the original email
        original_user_email = backup["users"][0].get("email", "")
        self.assertEqual(restored_user.email, original_user_email)


if __name__ == "__main__":
    unittest.main()