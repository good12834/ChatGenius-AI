import os
import sys
import tempfile
import unittest
from unittest.mock import patch

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from config import Config  # noqa: E402

Config.SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
Config.JWT_SECRET_KEY = "test-jwt-secret-key-for-unit-tests"
Config.SECRET_KEY = "test-secret-key"

from app import create_app  # noqa: E402
from app.agents.multi_agent.agent_supervisor import (  # noqa: E402
    AgentSupervisor,
)
from app.models import User  # noqa: E402
from app.services.patch_proposal_service import (  # noqa: E402
    PatchProposalService,
)
from extensions import db  # noqa: E402
from flask_jwt_extended import create_access_token  # noqa: E402

REPO_FILES = {
    "app/main.py": "def add(a, b):\n    return a - b\n",
    "app/utils.py": "def helper():\n    return 1\n",
}


class PatchProposalApiTests(unittest.TestCase):
    def setUp(self):
        self.repo_dir = tempfile.TemporaryDirectory()
        for relative, content in REPO_FILES.items():
            path = os.path.join(self.repo_dir.name, relative)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(content)

        PatchProposalService.reset()

        self.app = create_app()
        self.app.config.update(
            TESTING=True,
            SQLALCHEMY_DATABASE_URI="sqlite:///:memory:",
            JWT_SECRET_KEY="test-jwt-secret-key-for-unit-tests",
            SECRET_KEY="test-secret-key",
            AGENT_REPOSITORY_ROOT=self.repo_dir.name,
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
        PatchProposalService.reset()
        db.session.remove()
        db.drop_all()
        self.ctx.pop()
        self.repo_dir.cleanup()

    def create_proposal(self, **overrides):
        body = {
            "patches": [
                {
                    "path": "app/main.py",
                    "operation": "update",
                    "content": "def add(a, b):\n    return a + b\n",
                }
            ]
        }
        body.update(overrides)
        return self.client.post(
            "/api/agents/patches", headers=self.headers, json=body
        )

    def read_main(self):
        with open(
            os.path.join(self.repo_dir.name, "app", "main.py"),
            encoding="utf-8",
        ) as handle:
            return handle.read()

    def test_create_and_get_proposal(self):
        response = self.create_proposal()
        self.assertEqual(response.status_code, 201)

        body = response.get_json()
        proposal_id = body["proposal"]["proposal_id"]
        self.assertEqual(body["proposal"]["status"], "pending")
        self.assertEqual(body["proposal"]["file_count"], 1)
        self.assertIn("--- a/app/main.py", body["proposal"]["diff"])

        response = self.client.get(
            f"/api/agents/patches/{proposal_id}", headers=self.headers
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("+    return a + b", response.get_json()["proposal"]["diff"])

        response = self.client.get(
            f"/api/agents/patches/{proposal_id}", headers=self.other_headers
        )
        self.assertEqual(response.status_code, 404)

    def test_invalid_patches_are_rejected(self):
        response = self.create_proposal(patches=[
            {"path": ".env", "operation": "update", "content": "X=1"}
        ])
        self.assertEqual(response.status_code, 400)
        body = response.get_json()
        self.assertFalse(body["success"])
        self.assertTrue(body["errors"])

    def test_apply_requires_approval(self):
        proposal_id = self.create_proposal().get_json()["proposal"][
            "proposal_id"
        ]

        response = self.client.post(
            f"/api/agents/patches/{proposal_id}/apply",
            headers=self.headers,
            json={},
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("approval", response.get_json()["message"].lower())
        self.assertIn("a - b", self.read_main())

    def test_apply_and_rollback(self):
        proposal_id = self.create_proposal().get_json()["proposal"][
            "proposal_id"
        ]

        response = self.client.post(
            f"/api/agents/patches/{proposal_id}/apply",
            headers=self.headers,
            json={"approved": True},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.get_json()["applied"], ["app/main.py"]
        )
        self.assertIn("a + b", self.read_main())

        response = self.client.post(
            f"/api/agents/patches/{proposal_id}/apply",
            headers=self.headers,
            json={"approved": True},
        )
        self.assertEqual(response.status_code, 400)

        response = self.client.post(
            f"/api/agents/patches/{proposal_id}/rollback",
            headers=self.headers,
        )
        self.assertEqual(response.status_code, 200)
        self.assertGreaterEqual(response.get_json()["restored"], 1)
        self.assertIn("a - b", self.read_main())

    def test_foreign_apply_is_denied(self):
        proposal_id = self.create_proposal().get_json()["proposal"][
            "proposal_id"
        ]
        response = self.client.post(
            f"/api/agents/patches/{proposal_id}/apply",
            headers=self.other_headers,
            json={"approved": True},
        )
        self.assertEqual(response.status_code, 404)
        self.assertIn("a - b", self.read_main())

    def test_checks_are_not_run_by_default(self):
        response = self.create_proposal()
        self.assertEqual(response.status_code, 201)
        checks = response.get_json()["proposal"]["checks"]
        self.assertEqual(checks["status"], "not_run")
        self.assertEqual(checks["tests"]["status"], "not_run")
        self.assertEqual(checks["lint"]["status"], "not_run")
        self.assertEqual(
            response.get_json()["proposal"]["validation"]["status"], "passed"
        )

    def _write_test_file(self, expected):
        tests_dir = os.path.join(self.repo_dir.name, "tests")
        os.makedirs(tests_dir, exist_ok=True)
        with open(
            os.path.join(tests_dir, "test_main.py"), "w", encoding="utf-8"
        ) as handle:
            handle.write(
                "from app.main import add\n\n"
                "def test_add():\n"
                f"    assert add(2, 3) == {expected}\n"
            )

    def test_workspace_checks_pass(self):
        self._write_test_file(5)
        response = self.create_proposal(run_checks=True)
        checks = response.get_json()["proposal"]["checks"]

        self.assertEqual(checks["status"], "passed")
        self.assertEqual(checks["tests"]["status"], "passed")
        self.assertEqual(checks["lint"]["status"], "passed")

    def test_workspace_checks_fail(self):
        self._write_test_file(6)
        response = self.create_proposal(run_checks=True)
        checks = response.get_json()["proposal"]["checks"]

        self.assertEqual(checks["status"], "failed")
        self.assertEqual(checks["tests"]["status"], "failed")
        self.assertTrue(checks["tests"]["output"])

    def test_workspace_lint_failure(self):
        response = self.create_proposal(
            run_checks=True,
            patches=[
                {
                    "path": "app/main.py",
                    "operation": "update",
                    "content": "def add(a, b):\n    return a +\n",
                }
            ],
        )
        checks = response.get_json()["proposal"]["checks"]

        self.assertEqual(checks["status"], "failed")
        self.assertEqual(checks["lint"]["status"], "failed")
        self.assertGreaterEqual(checks["lint"]["errors"], 1)

    def test_workspace_checks_timeout(self):
        import subprocess
        from unittest.mock import patch as mock_patch

        self._write_test_file(5)

        with mock_patch(
            "app.services.patch_engine.subprocess.run",
            side_effect=subprocess.TimeoutExpired(cmd="pytest", timeout=5),
        ):
            response = self.create_proposal(
                run_checks=True, check_timeout=5
            )

        checks = response.get_json()["proposal"]["checks"]
        self.assertEqual(checks["status"], "timed_out")
        self.assertEqual(checks["tests"]["status"], "timed_out")

    def test_no_repository_configured(self):
        self.app.config["AGENT_REPOSITORY_ROOT"] = ""
        response = self.create_proposal()
        self.assertEqual(response.status_code, 503)


if __name__ == "__main__":
    unittest.main()
