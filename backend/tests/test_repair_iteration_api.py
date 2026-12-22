import os
import sys
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from config import Config  # noqa: E402

Config.SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
Config.JWT_SECRET_KEY = "test-jwt-secret-key-for-unit-tests"
Config.SECRET_KEY = "test-secret-key"

from app import create_app  # noqa: E402
from app.models import (  # noqa: E402
    DebuggingPlanRecord,
    RepairIterationRecord,
    RepairSessionRecord,
    User,
)
from app.services.iterative_repair_service import (  # noqa: E402
    IterativeRepairResult,
    IterativeRepairService,
    RepairIteration,
)
from app.services.repair_session_service import (  # noqa: E402
    RepairSessionControl,
    RepairSessionService,
)
from extensions import db  # noqa: E402
from flask_jwt_extended import create_access_token  # noqa: E402


def canned_result():
    return IterativeRepairResult(
        status="repaired",
        iterations=[
            RepairIteration(iteration=1, status="passed", feedback="ok")
        ],
        final_patches=[{"path": "app/main.py"}],
        final_diff="--- a/app/main.py",
        proposal_id="pp_test",
        requires_approval=True,
        reason="The repair passes the targeted tests.",
    )


class RepairIterationApiTests(unittest.TestCase):
    def setUp(self):
        RepairSessionControl.reset()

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

        self.client = self.app.test_client()
        self.headers = {
            "Authorization": (
                "Bearer " + create_access_token(identity=str(self.user.id))
            )
        }
        self.other_headers = {
            "Authorization": (
                "Bearer " + create_access_token(identity=str(self.other.id))
            )
        }

    def tearDown(self):
        RepairSessionControl.reset()
        db.session.remove()
        db.drop_all()
        self.ctx.pop()

    def _make_session(
        self,
        status,
        *,
        current_iteration=0,
        started=None,
        completed=None,
    ):
        record = RepairSessionService.create(
            self.user.id, error_text="boom"
        )
        record.status = status
        record.current_iteration = current_iteration
        if started is not None:
            record.started_at = started
        if completed is not None:
            record.completed_at = completed
        db.session.commit()
        return record

    def start(self, **overrides):
        body = {
            "error_text": "ZeroDivisionError: division by zero",
            "approved_scope": ["app/calc.py"],
        }
        body.update(overrides)
        return self.client.post(
            "/api/repair/iterations", headers=self.headers, json=body
        )

    def sync_launch(self):
        def launch(session_id, user_id, **kwargs):
            RepairSessionService.run_worker(
                self.app, session_id, user_id, **kwargs
            )

        return patch("app.routes.repair_routes._launch", side_effect=launch)

    def noop_launch(self):
        return patch("app.routes.repair_routes._launch")

    def test_start_and_get(self):
        with self.noop_launch():
            response = self.start()

        self.assertEqual(response.status_code, 202)
        session_id = response.get_json()["session"]["session_id"]
        self.assertEqual(
            response.get_json()["session"]["status"], "queued"
        )

        response = self.client.get(
            f"/api/repair/iterations/{session_id}", headers=self.headers
        )
        self.assertEqual(response.status_code, 200)

        response = self.client.get(
            f"/api/repair/iterations/{session_id}",
            headers=self.other_headers,
        )
        self.assertEqual(response.status_code, 404)

        self.assertEqual(
            self.client.post(
                "/api/repair/iterations",
                json={"error_text": "x"},
            ).status_code,
            401,
        )

    def test_worker_completes_the_session(self):
        with self.sync_launch(), patch.object(
            IterativeRepairService, "run", return_value=canned_result()
        ):
            response = self.start()

        session_id = response.get_json()["session"]["session_id"]
        record = db.session.get(RepairSessionRecord, session_id)

        self.assertEqual(record.status, "completed")
        self.assertEqual(record.proposal_id, "pp_test")
        self.assertEqual(record.result["status"], "repaired")

        results = self.client.get(
            f"/api/repair/iterations/{session_id}/results",
            headers=self.headers,
        ).get_json()
        self.assertEqual(results["status"], "completed")
        self.assertEqual(results["proposal_id"], "pp_test")

    def test_cancel_running_session(self):
        record = RepairSessionService.create(
            self.user.id,
            error_text="boom",
            max_iterations=3,
        )
        record.status = "running"
        db.session.commit()
        event = RepairSessionControl.register(record.id)

        response = self.client.post(
            f"/api/repair/iterations/{record.id}/cancel",
            headers=self.headers,
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.get_json()["signalled"])
        self.assertTrue(event.is_set())

        db.session.refresh(record)
        self.assertEqual(record.status, "cancel_requested")
        self.assertIsNotNone(record.cancel_requested_at)

        response = self.client.post(
            f"/api/repair/iterations/{record.id}/cancel",
            headers=self.other_headers,
        )
        self.assertEqual(response.status_code, 404)

    def test_resume_idempotency_and_duplicate_prevention(self):
        record = RepairSessionService.create(
            self.user.id, error_text="boom"
        )
        record.status = "interrupted"
        db.session.commit()

        with self.noop_launch():
            first = self.client.post(
                f"/api/repair/iterations/{record.id}/resume",
                headers=self.headers,
                json={"idempotency_key": "resume-key-1"},
            )
            replay = self.client.post(
                f"/api/repair/iterations/{record.id}/resume",
                headers=self.headers,
                json={"idempotency_key": "resume-key-1"},
            )
            duplicate = self.client.post(
                f"/api/repair/iterations/{record.id}/resume",
                headers=self.headers,
                json={"idempotency_key": "resume-key-2"},
            )

        self.assertEqual(first.status_code, 200)
        self.assertTrue(first.get_json()["resumed"])
        self.assertEqual(replay.status_code, 200)
        self.assertTrue(replay.get_json()["idempotent_replay"])
        self.assertEqual(duplicate.status_code, 409)

    def test_resume_revalidates_plan_ownership(self):
        foreign_plan = DebuggingPlanRecord(
            user_id=self.other.id,
            status="ready_for_review",
            plan={"strategies": []},
        )
        db.session.add(foreign_plan)
        db.session.commit()

        record = RepairSessionService.create(
            self.user.id, error_text="boom", plan_id=foreign_plan.id
        )
        record.status = "interrupted"
        db.session.commit()

        with self.noop_launch():
            response = self.client.post(
                f"/api/repair/iterations/{record.id}/resume",
                headers=self.headers,
            )

        self.assertEqual(response.status_code, 403)

        db.session.refresh(record)
        self.assertEqual(record.status, "failed")

    def test_events_and_ownership(self):
        record = RepairSessionService.create(
            self.user.id, error_text="boom"
        )
        for iteration in (1, 2):
            db.session.add(RepairIterationRecord(
                user_id=self.user.id,
                session_id=record.id,
                iteration=iteration,
                status="failed" if iteration == 1 else "passed",
                patch_count=1,
            ))
        db.session.commit()

        response = self.client.get(
            f"/api/repair/iterations/{record.id}/events",
            headers=self.headers,
        )
        events = response.get_json()["events"]
        self.assertEqual([event["iteration"] for event in events], [1, 2])

        response = self.client.get(
            f"/api/repair/iterations/{record.id}/events",
            headers=self.other_headers,
        )
        self.assertEqual(response.status_code, 404)

    def test_stale_running_session_becomes_interrupted(self):
        record = RepairSessionService.create(
            self.user.id, error_text="boom"
        )
        record.status = "running"
        record.updated_at = datetime.now(timezone.utc) - timedelta(hours=2)
        db.session.commit()

        response = self.client.get(
            f"/api/repair/iterations/{record.id}", headers=self.headers
        )
        self.assertEqual(
            response.get_json()["session"]["status"], "interrupted"
        )

    def test_history_list_and_filters(self):
        completed = self._make_session("completed")
        failed = self._make_session("failed")
        cancelled = self._make_session("cancelled")

        body = self.client.get(
            "/api/repair/iterations", headers=self.headers
        ).get_json()
        self.assertEqual(body["total"], 3)
        self.assertEqual(
            [item["session_id"] for item in body["sessions"]],
            [cancelled.id, failed.id, completed.id],
        )

        filtered = self.client.get(
            "/api/repair/iterations?status=failed", headers=self.headers
        ).get_json()
        self.assertEqual(
            [item["session_id"] for item in filtered["sessions"]],
            [failed.id],
        )

        limited = self.client.get(
            "/api/repair/iterations?limit=1&offset=1", headers=self.headers
        ).get_json()
        self.assertEqual(
            [item["session_id"] for item in limited["sessions"]],
            [failed.id],
        )

        self.assertEqual(
            self.client.get(
                "/api/repair/iterations?plan_id=nope", headers=self.headers
            ).status_code,
            400,
        )

    def test_analytics_matches_records(self):
        now = datetime.now(timezone.utc)
        self._make_session(
            "completed",
            current_iteration=2,
            started=now,
            completed=now + timedelta(seconds=10),
        )
        self._make_session(
            "completed",
            current_iteration=4,
            started=now,
            completed=now + timedelta(seconds=30),
        )
        self._make_session("failed", current_iteration=1)
        self._make_session("cancelled", current_iteration=1)
        self._make_session("interrupted", current_iteration=1)

        session = RepairSessionRecord.query.first()
        db.session.add(RepairIterationRecord(
            user_id=self.user.id,
            session_id=session.id,
            iteration=1,
            status="regression",
            patch_count=1,
        ))
        db.session.commit()

        analytics = self.client.get(
            "/api/repair/analytics", headers=self.headers
        ).get_json()["analytics"]

        self.assertEqual(analytics["total_sessions"], 5)
        self.assertEqual(analytics["completed"], 2)
        self.assertEqual(analytics["failed"], 1)
        self.assertEqual(analytics["cancelled"], 1)
        self.assertEqual(analytics["interrupted"], 1)
        self.assertEqual(analytics["success_rate"], 0.4)
        self.assertEqual(analytics["average_iterations"], 1.8)
        self.assertEqual(analytics["regression_sessions"], 1)
        self.assertEqual(analytics["regression_frequency"], 0.2)
        self.assertEqual(analytics["average_duration_seconds"], 20.0)

    def test_history_is_owner_scoped(self):
        RepairSessionService.create(self.other.id, error_text="other")

        self.assertEqual(
            self.client.get(
                "/api/repair/iterations", headers=self.headers
            ).get_json()["total"],
            0,
        )
        self.assertEqual(
            self.client.get(
                "/api/repair/analytics", headers=self.headers
            ).get_json()["analytics"]["total_sessions"],
            0,
        )

    def test_history_survives_new_client_and_is_immutable(self):
        record = RepairSessionService.create(
            self.user.id, error_text="keep me"
        )

        # A fresh client (as after a Flask restart) still sees the record.
        new_client = self.app.test_client()
        body = new_client.get(
            "/api/repair/iterations", headers=self.headers
        ).get_json()
        self.assertEqual(
            [item["session_id"] for item in body["sessions"]], [record.id]
        )

        # There is no delete endpoint, so audit evidence cannot be erased.
        self.assertEqual(
            new_client.delete(
                f"/api/repair/iterations/{record.id}", headers=self.headers
            ).status_code,
            405,
        )
        self.assertEqual(
            self.client.get(
                f"/api/repair/iterations/{record.id}", headers=self.headers
            ).status_code,
            200,
        )

    def test_start_validation(self):
        response = self.client.post(
            "/api/repair/iterations", headers=self.headers, json={}
        )
        self.assertEqual(response.status_code, 400)

        response = self.start(plan_id="nope")
        self.assertEqual(response.status_code, 400)

        response = self.start(plan_id=999999)
        self.assertEqual(response.status_code, 404)

        response = self.start(approved_scope="app")
        self.assertEqual(response.status_code, 400)


if __name__ == "__main__":
    unittest.main()
