import os
import sys
import tempfile
import unittest

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from config import Config  # noqa: E402

Config.SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
Config.JWT_SECRET_KEY = "test-jwt-secret-key-for-unit-tests"
Config.SECRET_KEY = "test-secret-key"

from app import create_app  # noqa: E402
from app.models import User  # noqa: E402
from extensions import db  # noqa: E402
from flask_jwt_extended import create_access_token  # noqa: E402

FILES = {
    "app/__init__.py": "",
    "app/calc.py": "def divide(a, b):\n    return a / b\n",
    "app/other.py": "OTHER = 1\n",
    "tests/test_calc.py": (
        "from app.calc import divide\n\n"
        "def test_divide():\n"
        "    assert divide(1, 0) == 0\n"
    ),
}

CALC_ERROR = """Traceback (most recent call last):
  File "C:\\project\\app\\calc.py", line 2, in divide
    return a / b
ZeroDivisionError: division by zero
"""

FIX_PATCH = {
    "path": "app/calc.py",
    "operation": "update",
    "content": (
        "def divide(a, b):\n    if b == 0:\n        return 0\n"
        "    return a / b\n"
    ),
}


class DebuggingApiTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = self.temp_dir.name
        for relative, content in FILES.items():
            path = os.path.join(self.root, relative)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(content)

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
        db.session.remove()
        db.drop_all()
        self.ctx.pop()
        self.temp_dir.cleanup()

    def create_plan(self):
        response = self.client.post(
            "/api/debugging/plans",
            headers=self.headers,
            json={"error_text": CALC_ERROR},
        )
        self.assertEqual(response.status_code, 201)
        return response.get_json()["plan_id"]

    def read_calc(self):
        with open(
            os.path.join(self.root, "app", "calc.py"), encoding="utf-8"
        ) as handle:
            return handle.read()

    def test_requires_auth(self):
        self.assertEqual(
            self.client.post(
                "/api/debugging/analyze", json={"error_text": "x"}
            ).status_code,
            401,
        )

    def test_analyze(self):
        response = self.client.post(
            "/api/debugging/analyze",
            headers=self.headers,
            json={"error_text": CALC_ERROR},
        )
        self.assertEqual(response.status_code, 200)
        data = response.get_json()
        self.assertEqual(data["error"]["language"], "python")
        self.assertEqual(data["analysis"]["error_type"], "ZeroDivisionError")
        self.assertTrue(data["analysis"]["root_causes"])

        response = self.client.post(
            "/api/debugging/analyze",
            headers=self.headers,
            json={"error_text": "  "},
        )
        self.assertEqual(response.status_code, 400)

    def test_plan_persistence_and_ownership(self):
        plan_id = self.create_plan()

        response = self.client.get(
            f"/api/debugging/plans/{plan_id}", headers=self.headers
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.get_json()["record"]["error_type"], "ZeroDivisionError"
        )

        response = self.client.get(
            f"/api/debugging/plans/{plan_id}", headers=self.other_headers
        )
        self.assertEqual(response.status_code, 404)

    def test_reproduce(self):
        response = self.client.post(
            "/api/debugging/reproduce",
            headers=self.headers,
            json={"error_text": CALC_ERROR, "timeout": 30},
        )
        self.assertEqual(response.status_code, 200)
        reproduction = response.get_json()["reproduction"]
        self.assertEqual(reproduction["status"], "reproduced")
        self.assertTrue(reproduction["original_error_matched"])

    def test_full_repair_flow(self):
        plan_id = self.create_plan()

        response = self.client.post(
            f"/api/debugging/plans/{plan_id}/prepare",
            headers=self.headers,
            json={"patches": [FIX_PATCH]},
        )
        self.assertEqual(response.status_code, 201)
        proposal_id = response.get_json()["proposal"]["proposal_id"]

        response = self.client.post(
            f"/api/debugging/plans/{plan_id}/approve",
            headers=self.headers,
            json={"proposal_id": proposal_id},
        )
        self.assertEqual(response.status_code, 403)

        response = self.client.post(
            f"/api/debugging/plans/{plan_id}/approve",
            headers=self.headers,
            json={"proposal_id": proposal_id, "confirm": True},
        )
        self.assertEqual(response.status_code, 200)

        response = self.client.post(
            f"/api/debugging/plans/{plan_id}/execute",
            headers=self.headers,
            json={},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.get_json()["execution"]["status"], "success"
        )
        self.assertIn("if b == 0", self.read_calc())

        response = self.client.post(
            f"/api/debugging/plans/{plan_id}/verify",
            headers=self.headers,
            json={
                "error_text": CALC_ERROR,
                "proposal_id": proposal_id,
                "test_files": ["tests/test_calc.py"],
            },
        )
        self.assertEqual(response.status_code, 200)
        verification = response.get_json()["verification"]
        self.assertEqual(verification["status"], "passed")

        record = self.client.get(
            f"/api/debugging/plans/{plan_id}", headers=self.headers
        ).get_json()["record"]
        self.assertEqual(
            record["plan"]["verification"]["status"], "passed"
        )
        self.assertEqual(
            record["plan"]["execution"]["status"], "success"
        )

    def test_out_of_scope_patch_is_rejected(self):
        plan_id = self.create_plan()

        response = self.client.post(
            f"/api/debugging/plans/{plan_id}/prepare",
            headers=self.headers,
            json={
                "patches": [FIX_PATCH],
                "approved_paths": ["app/other.py"],
            },
        )
        self.assertEqual(response.status_code, 403)

    def test_foreign_plan_actions_are_denied(self):
        plan_id = self.create_plan()

        for suffix, body in (
            ("prepare", {"patches": [FIX_PATCH]}),
            ("execute", {}),
            (
                "verify",
                {
                    "error_text": CALC_ERROR,
                    "test_files": ["tests/test_calc.py"],
                },
            ),
        ):
            response = self.client.post(
                f"/api/debugging/plans/{plan_id}/{suffix}",
                headers=self.other_headers,
                json=body,
            )
            self.assertEqual(response.status_code, 404, suffix)


if __name__ == "__main__":
    unittest.main()
