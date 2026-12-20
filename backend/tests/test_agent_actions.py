import os
import sys
import unittest

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from config import Config  # noqa: E402

Config.SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
Config.JWT_SECRET_KEY = "test-jwt-secret-key-for-unit-tests"
Config.SECRET_KEY = "test-secret-key"

from app import create_app  # noqa: E402
from app.models import (  # noqa: E402
    AgentActionRecord,
    AgentRun,
    AgentRunTask,
    User,
)
from app.services.agent_action_service import (  # noqa: E402
    AgentActionError,
    AgentActionService,
    AgentActionUncertain,
)
from extensions import db  # noqa: E402


class AgentActionTests(unittest.TestCase):
    def setUp(self):
        self.app = create_app()
        self.app.config.update(
            TESTING=True,
            SQLALCHEMY_DATABASE_URI="sqlite:///:memory:",
            JWT_SECRET_KEY="test-jwt-secret-key-for-unit-tests",
            SECRET_KEY="test-secret-key",
        )
        self.ctx = self.app.app_context()
        self.ctx.push()
        db.drop_all()
        db.create_all()

        self.user = User(
            name="alice",
            email="alice@example.com",
            password_hash="hashed",
            is_active=True,
        )
        self.other = User(
            name="bob",
            email="bob@example.com",
            password_hash="hashed",
            is_active=True,
        )
        db.session.add_all([self.user, self.other])
        db.session.commit()

        self.run = AgentRun(
            user_id=self.user.id,
            task_id="task_actions",
            message="do it",
            status="partial",
        )
        db.session.add(self.run)
        db.session.commit()

        self.task = AgentRunTask(
            run_id=self.run.id,
            user_id=self.user.id,
            step_id="step_1",
            agent_name="data",
            status="failed",
        )
        db.session.add(self.task)
        db.session.commit()

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        self.ctx.pop()

    def begin(self, action_name="retry_data"):
        return AgentActionService.begin(
            run_id=self.run.id,
            task_id=self.task.id,
            user_id=self.user.id,
            action_name=action_name,
        )

    def test_key_format(self):
        self.assertEqual(
            AgentActionService.build_key(5, 9, "retry_data"),
            "5:9:retry_data",
        )
        self.assertEqual(
            AgentActionService.build_key(5, None, "report"),
            "5:run:report",
        )

    def test_begin_complete_and_replay(self):
        action = self.begin()
        self.assertEqual(action["status"], "executing")
        self.assertFalse(action["replayed"])

        self.assertTrue(AgentActionService.complete(
            action["action_id"], result={"report_id": 12}
        ))

        replay = self.begin()
        self.assertTrue(replay["replayed"])
        self.assertEqual(replay["result"], {"report_id": 12})
        self.assertEqual(replay["action_id"], action["action_id"])

    def test_executing_becomes_unknown(self):
        action = self.begin()

        with self.assertRaises(AgentActionUncertain):
            self.begin()

        record = db.session.get(AgentActionRecord, action["action_id"])
        self.assertEqual(record.status, "unknown")

        # Unknown actions are never retried blindly.
        with self.assertRaises(AgentActionUncertain):
            self.begin()

    def test_reconcile_unknown_then_replay(self):
        action = self.begin()
        with self.assertRaises(AgentActionUncertain):
            self.begin()

        reconciled = AgentActionService.reconcile(
            action["action_id"],
            user_id=self.user.id,
            status="succeeded",
            result={"manual": True},
            note="checked the provider dashboard",
            confirm=True,
        )
        self.assertEqual(reconciled["status"], "succeeded")
        self.assertEqual(reconciled["reconciled_by"], self.user.id)
        self.assertEqual(len(reconciled["reconciliation_log"]), 1)
        entry = reconciled["reconciliation_log"][0]
        self.assertEqual(entry["by"], self.user.id)
        self.assertEqual(entry["decision"], "succeeded")
        self.assertEqual(entry["note"], "checked the provider dashboard")
        self.assertTrue(entry["at"])

        replay = self.begin()
        self.assertTrue(replay["replayed"])
        self.assertEqual(replay["result"], {"manual": True})

    def test_reconcile_guards(self):
        action = self.begin()
        with self.assertRaises(AgentActionUncertain):
            self.begin()

        with self.assertRaises(ValueError):
            AgentActionService.reconcile(
                action["action_id"],
                user_id=self.user.id,
                status="succeeded",
                confirm=False,
            )

        with self.assertRaises(PermissionError):
            AgentActionService.reconcile(
                action["action_id"],
                user_id=self.other.id,
                status="succeeded",
                confirm=True,
            )

        with self.assertRaises(ValueError):
            AgentActionService.reconcile(
                action["action_id"],
                user_id=self.user.id,
                status="maybe",
                confirm=True,
            )

        AgentActionService.reconcile(
            action["action_id"],
            user_id=self.user.id,
            status="failed",
            confirm=True,
        )

        with self.assertRaises(AgentActionError):
            AgentActionService.reconcile(
                action["action_id"],
                user_id=self.user.id,
                status="succeeded",
                confirm=True,
            )

    def test_failed_action_can_be_reclaimed(self):
        action = self.begin()
        AgentActionService.complete(action["action_id"], error="boom")

        second = self.begin()
        self.assertFalse(second["replayed"])
        self.assertEqual(second["status"], "executing")
        self.assertEqual(second["action_id"], action["action_id"])

    def test_key_is_owned_by_one_user(self):
        self.begin()

        with self.assertRaises(AgentActionError):
            AgentActionService.begin(
                run_id=self.run.id,
                task_id=self.task.id,
                user_id=self.other.id,
                action_name="retry_data",
            )


if __name__ == "__main__":
    unittest.main()
