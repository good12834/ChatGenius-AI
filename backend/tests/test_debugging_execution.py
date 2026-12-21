import os
import sys
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone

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
    AuditLog,
    User,
)
from app.services.debugging_execution_service import (  # noqa: E402
    DebuggingExecutionDenied,
    DebuggingExecutionError,
    DebuggingExecutionService,
)
from app.services.debugging_plan_service import (  # noqa: E402
    DebuggingPlan,
    DebuggingPlanGenerator,
    FixStrategy,
)
from extensions import db  # noqa: E402

ORIGINAL = "def add(a, b):\n    return a - b\n"
FIXED = "def add(a, b):\n    return a + b\n"


class DebuggingExecutionTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = self.temp_dir.name
        os.makedirs(os.path.join(self.root, "app"))
        with open(
            os.path.join(self.root, "app", "main.py"), "w", encoding="utf-8"
        ) as handle:
            handle.write(ORIGINAL)
        with open(
            os.path.join(self.root, "app", "other.py"), "w", encoding="utf-8"
        ) as handle:
            handle.write("OTHER = 1\n")

        self.app = create_app()
        self.app.config.update(
            TESTING=True,
            SQLALCHEMY_DATABASE_URI="sqlite:///:memory:",
            JWT_SECRET_KEY="test-jwt-secret-key-for-unit-tests",
            SECRET_KEY="test-secret-key",
            AGENT_REPOSITORY_ROOT=self.root,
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

        self.agent_run = AgentRun(
            user_id=self.user.id,
            task_id="task_debug",
            message="debug",
            status="completed",
        )
        db.session.add(self.agent_run)
        db.session.commit()

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        self.ctx.pop()
        self.temp_dir.cleanup()

    def make_plan(self, user=None):
        plan = DebuggingPlan(
            status="ready_for_review",
            error_type="ValueError",
            error_message="bad value",
            root_cause_id="rc_1_test",
            reproduction_status="reproduced",
            strategies=[
                FixStrategy(
                    title="Fix app/main.py",
                    confidence=0.8,
                    affected_files=["app/main.py"],
                    evidence=["frame in app/main.py"],
                    verification=["run the test"],
                )
            ],
        )
        return DebuggingPlanGenerator.persist(
            plan,
            user_id=(user or self.user).id,
            run_id=self.agent_run.id,
        )

    def patch(self, path="app/main.py", content=FIXED, operation="update"):
        return {
            "path": path,
            "operation": operation,
            "content": content,
        }

    def prepare(self, plan_id, **kwargs):
        kwargs.setdefault("patches", [self.patch()])
        kwargs.setdefault("repository_root", self.root)
        return DebuggingExecutionService.prepare(
            plan_id, self.user.id, **kwargs
        )

    def read_main(self):
        with open(
            os.path.join(self.root, "app", "main.py"), encoding="utf-8"
        ) as handle:
            return handle.read()

    # ------------------------------------------------------------------
    def test_approved_repair_succeeds(self):
        plan_id = self.make_plan()
        prepared = self.prepare(plan_id)
        proposal_id = prepared["proposal"]["proposal_id"]

        with self.assertRaises(DebuggingExecutionDenied):
            DebuggingExecutionService.approve(
                plan_id, self.user.id, proposal_id=proposal_id, confirm=False
            )

        DebuggingExecutionService.approve(
            plan_id, self.user.id, proposal_id=proposal_id, confirm=True
        )
        state = DebuggingExecutionService.execute(plan_id, self.user.id)

        self.assertEqual(state["status"], "success")
        self.assertEqual(state["applied"], ["app/main.py"])
        self.assertIn("a + b", self.read_main())

        self.assertGreaterEqual(
            AuditLog.query.filter_by(category="debugging").count(), 3
        )
        action = AgentActionRecord.query.filter_by(
            action_name=DebuggingExecutionService._action_name(
                plan_id, proposal_id
            )
        ).first()
        self.assertEqual(action.status, "succeeded")

    def test_unapproved_repair_is_rejected(self):
        plan_id = self.make_plan()
        self.prepare(plan_id)

        with self.assertRaises(DebuggingExecutionDenied):
            DebuggingExecutionService.execute(plan_id, self.user.id)

        self.assertEqual(self.read_main(), ORIGINAL)

    def test_stale_approval_is_rejected(self):
        plan_id = self.make_plan()
        proposal_id = self.prepare(plan_id)["proposal"]["proposal_id"]
        DebuggingExecutionService.approve(
            plan_id, self.user.id, proposal_id=proposal_id, confirm=True
        )

        from app.models import DebuggingPlanRecord

        record = db.session.get(DebuggingPlanRecord, plan_id)
        state = DebuggingExecutionService._state(record)
        state["approved_at"] = (
            datetime.now(timezone.utc) - timedelta(hours=3)
        ).isoformat()
        DebuggingExecutionService._save_state(record, state)

        with self.assertRaises(DebuggingExecutionDenied):
            DebuggingExecutionService.execute(plan_id, self.user.id)

        self.assertEqual(self.read_main(), ORIGINAL)

    def test_ownership_is_enforced(self):
        plan_id = self.make_plan()

        with self.assertRaises(LookupError):
            DebuggingExecutionService.prepare(
                plan_id,
                self.other.id,
                patches=[self.patch()],
                repository_root=self.root,
            )

    def test_out_of_scope_patch_is_rejected(self):
        plan_id = self.make_plan()

        with self.assertRaises(DebuggingExecutionDenied):
            self.prepare(
                plan_id,
                patches=[self.patch(path="app/other.py", content="X = 2\n")],
                approved_paths=["app/main.py"],
            )

        self.assertEqual(self.read_main(), ORIGINAL)

    def test_failed_execution_keeps_evidence(self):
        plan_id = self.make_plan()
        prepared = self.prepare(
            plan_id,
            patches=[self.patch(path="app/new.py", content="NEW = 1\n", operation="create")],
            approved_paths=["app/new.py"],
        )
        proposal_id = prepared["proposal"]["proposal_id"]

        # The file appears after preparation, so applying must fail.
        target = os.path.join(self.root, "app", "new.py")
        with open(target, "w", encoding="utf-8") as handle:
            handle.write("PREEXISTING = 1\n")

        DebuggingExecutionService.approve(
            plan_id, self.user.id, proposal_id=proposal_id, confirm=True
        )

        with self.assertRaises(DebuggingExecutionError):
            DebuggingExecutionService.execute(plan_id, self.user.id)

        from app.models import DebuggingPlanRecord

        record = db.session.get(DebuggingPlanRecord, plan_id)
        state = DebuggingExecutionService._state(record)
        self.assertEqual(state["status"], "failed")
        self.assertTrue(state["error"])
        with open(target, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "PREEXISTING = 1\n")

    def test_cancellation_prevents_execution(self):
        plan_id = self.make_plan()
        proposal_id = self.prepare(plan_id)["proposal"]["proposal_id"]
        DebuggingExecutionService.approve(
            plan_id, self.user.id, proposal_id=proposal_id, confirm=True
        )

        cancel = threading.Event()
        cancel.set()
        state = DebuggingExecutionService.execute(
            plan_id, self.user.id, cancel_event=cancel
        )

        self.assertEqual(state["status"], "cancelled")
        self.assertEqual(self.read_main(), ORIGINAL)

    def test_unknown_action_is_not_retried(self):
        plan_id = self.make_plan()
        proposal_id = self.prepare(plan_id)["proposal"]["proposal_id"]
        DebuggingExecutionService.approve(
            plan_id, self.user.id, proposal_id=proposal_id, confirm=True
        )

        db.session.add(AgentActionRecord(
            run_id=self.agent_run.id,
            user_id=self.user.id,
            action_name=DebuggingExecutionService._action_name(
                plan_id, proposal_id
            ),
            idempotency_key=(
                f"{self.agent_run.id}:run:"
                + DebuggingExecutionService._action_name(
                    plan_id, proposal_id
                )
            ),
            status="executing",
        ))
        db.session.commit()

        with self.assertRaises(DebuggingExecutionDenied) as caught:
            DebuggingExecutionService.execute(plan_id, self.user.id)
        self.assertIn("unknown", str(caught.exception).lower())

        from app.models import DebuggingPlanRecord

        record = db.session.get(DebuggingPlanRecord, plan_id)
        self.assertEqual(
            DebuggingExecutionService._state(record)["status"], "unknown"
        )
        self.assertEqual(self.read_main(), ORIGINAL)


if __name__ == "__main__":
    unittest.main()
