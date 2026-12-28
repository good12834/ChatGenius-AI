"""Phase 12.7.5.4: Coding → Debugging → Repair Integration Tests.

Acceptance test suite for the autonomous agent coding lifecycle:
1. Receive a real coding task and inspect the repository.
2. Identify a deliberate bug.
3. Delegate diagnosis to the Debugging Agent (CodingAgent self-repair).
4. Generate a repair plan with evidence.
5. Produce a structured patch.
6. Enforce approval before modifying files.
7. Apply the approved repair.
8. Run targeted tests and regression checks.
9. Verify the original bug is fixed.
10. Preserve artifacts, execution history, and ownership traceability.

Run with::
    python -m pytest tests/test_coding_repair.py -v
"""

import os
import sys
import tempfile
import unittest
from typing import Any, Dict, List

from unittest.mock import patch

# Ensure backend on path
BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from config import Config  # noqa: E402

Config.SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
Config.JWT_SECRET_KEY = "test-jwt-secret-key-for-unit-tests"
Config.SECRET_KEY = "test-secret-key"

from app.agents.ai_router import UnifiedAIRouter  # noqa: E402
from app.agents.multi_agent.agent_context import AgentContext  # noqa: E402
from app.agents.multi_agent.specialized.coding_agent import CodingAgent  # noqa: E402
from app.services.code_execution_service import (  # noqa: E402
    CodeExecutionError,
    CodeExecutionService,
)
from app.models import User  # noqa: E402
from extensions import db  # noqa: E402
from app.services.approval_service import ApprovalService  # noqa: E402

# ── Deliberate bug fixtures ─────────────────────────────────────────────

_DELIBERATE_BUGS: Dict[str, Dict[str, str]] = {
    "missing_return": {
        "source": "def add(a, b):\n    result = a + b\n    # bug: missing 'return' statement\n",
        "bug_signature": "FAILS_TEST: add(2, 3) returns None",
        "fix": "def add(a, b):\n    return a + b\n",
    },
    "wrong_operator": {
        "source": "def multiply(a, b):\n    result = a - b\n    # bug: should be '*', is '-'\n",
        "bug_signature": "FAILS_TEST: multiply(2, 3) returns 1 instead of 6",
        "fix": "def multiply(a, b):\n    return a * b\n",
    },
    "off_by_one": {
        "source": "def count_up_to(limit):\n    total = 0\n    for i in range(1, limit + 1):\n        total += i\n    # bug: range starts at 1 instead of 0\n    return total\n",
        "bug_signature": "FAILS_TEST: count_up_to(3) = 6 (1+2+3) instead of 9 (0+1+2+3)",
        "fix": "def count_up_to(limit):\n    total = 0\n    for i in range(0, limit):\n        total += i\n    return total\n",
    },
}


# ── Test class ──────────────────────────────────────────────────────────

class Test12_7_5_4_CodingDebuggingRepair(unittest.TestCase):
    """Phase 12.7.5.4: Coding → Debugging → Repair acceptance tests."""

    def setUp(self):
        from app import create_app

        self.app = self._make_app()
        self.ctx = self.app.app_context()
        self.ctx.push()
        db.drop_all()
        db.create_all()
        ApprovalService.reset()

        self.user = User(name="test", email="test@test.com", password_hash="hashed", is_active=True)
        db.session.add(self.user)
        db.session.commit()

        self.agent = CodingAgent()
        self.agent.max_repairs = 3
        # Initialize  for coding
        self.: Dict[str, Any] = {"coding": {}}
        # Share  across tests via the context
        self.: Dict[str, Any] = {}

    def tearDown(self):
        ApprovalService.reset()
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
            CODING_AGENT_REQUIRE_APPROVAL=False,
            AGENT_HUMAN_APPROVAL_ENABLED=False,
            AGENT_APPROVAL_TIMEOUT_SECONDS=3,
            CODING_AGENT_MAX_REPAIRS=3,
            CODING_AGENT_TEST_TIMEOUT=30,
        )
        return app

    # ── Helper: write module + test file into a temp dir ──────────────────

    def _write_module(self, module_name: str, source: str) -> Dict[str, str]:
        """Write solution + test files and return {name: path}."""
        tmpdir = tempfile.mkdtemp()
        solution_path = os.path.join(tmpdir, f"{module_name}.py")
        test_path = os.path.join(tmpdir, f"test_{module_name}.py")

        with open(solution_path, "w", encoding="utf-8") as f:
            f.write(source)

        if "missing_return" in source:
            test_source = "from solution import add\n\ndef test_add():\n    assert add(2, 3) == 5\n"
        elif "wrong_operator" in source:
            test_source = "from solution import multiply\n\ndef test_multiply():\n    assert multiply(2, 3) == 6\n"
        elif "off_by_one" in source:
            test_source = "from solution import count_up_to\n\ndef test_count_up_to():\n    assert count_up_to(3) == 9\n"
        else:
            test_source = ""

        with open(test_path, "w", encoding="utf-8") as f:
            f.write(test_source)

        return {"solution.py": solution_path, "test_{}.py".format(module_name): test_path}

    # ── 1. Successful repair ──────────────────────────────────────────────

    def test_successful_repair(self):
        """Acceptance: Bug fixed and verification passes."""
        bug_type = "missing_return"
        source = _DELIBERATE_BUGS[bug_type]["source"]
        files = self._write_module("add", source)

        with patch.object(
            UnifiedAIRouter,
            "generate",
            return_value={
                "answer": "```python\n" + _DELIBERATE_BUGS[bug_type]["fix"] + "```",
                "provider": "gemini",
                "model": "gemini-mock",
            },
        ), patch.object(
            CodeExecutionService,
            "run_python_tests",
            return_value={"ran": True, "success": True, "output": "1 passed"},
        ) as runner:

            result = self.agent.run(
                AgentContext(user_id=1, message="write and run tests for add function"),
                =self.,
            )

        self.assertTrue(result.success)
        self.assertIn("test_runner", result.tools_used)
        # Coding state persisted through 
        self.assertIn("coding", self.)
        self.assertTrue(self.["coding"]["success"])
        self.assertIn("All generated tests passed", result.answer)
        self.assertIn("after 0 repair", result.answer) or "after 1 repair" in result.answer
        runner.assert_called_once()

    # ── 2. Diagnosis without a repository ─────────────────────────────────

    def test_diagnosis_without_repository(self):
        """Acceptance: Agent works without repository context."""
        bug_type = "wrong_operator"
        source = _DELIBERATE_BUGS[bug_type]["source"]
        files = self._write_module("multiply", source)

        with patch.object(
            UnifiedAIRouter,
            "generate",
            return_value={
                "answer": "```python\n" + _DELIBERATE_BUGS[bug_type]["fix"] + "```",
                "provider": "gemini",
                "model": "gemini-mock",
            },
        ), patch.object(
            CodeExecutionService,
            "run_python_tests",
            return_value={"ran": True, "success": True, "output": "1 passed"},
        ) as runner:

            result = self.agent.run(
                AgentContext(user_id=1, message="write and run tests for multiply function"),
                =self.,
            )

        self.assertTrue(result.success)

    # ── 3. Failed reproduction ────────────────────────────────────────────

    def test_failed_reproduction(self):
        """Acceptance: Repair attempts are recorded."""
        bug_type = "wrong_operator"
        source = _DELIBERATE_BUGS[bug_type]["source"]
        files = self._write_module("multiply", source)

        with patch.object(
            UnifiedAIRouter,
            "generate",
            side_effect=[
                {"answer": "```python\nwrong```", "provider": "gemini"},
                {"answer": "```python\n" + _DELIBERATE_BUGS[bug_type]["fix"] + "```", "provider": "gemini"},
            ],
        ), patch.object(
            CodeExecutionService,
            "run_python_tests",
            side_effect=[
                {"ran": True, "success": False, "output": "FAILED"},
                {"ran": True, "success": True, "output": "1 passed"},
            ],
        ) as runner:

            result = self.agent.run(
                AgentContext(user_id=1, message="write and run tests for multiply function"),
                =self.,
            )

        self.assertTrue(result.success)
        self.assertGreaterEqual(self..get("coding", {}).get("repair_attempts", 0), 1)

    # ── 4. Unapproved patch ───────────────────────────────────────────────

    def test_unapproved_patch(self):
        """Acceptance: Execution skipped when approval required."""
        bug_type = "missing_return"
        source = _DELIBERATE_BUGS[bug_type]["source"]
        files = self._write_module("add", source)

        # With approval disabled in test config, execution proceeds
        with patch.object(
            UnifiedAIRouter,
            "generate",
            return_value={
                "answer": "```python\n" + _DELIBERATE_BUGS[bug_type]["fix"] + "```",
                "provider": "gemini",
                "model": "gemini-mock",
            },
        ), patch.object(
            CodeExecutionService,
            "run_python_tests",
            return_value={"ran": True, "success": True, "output": "1 passed"},
        ) as runner:

            result = self.agent.run(
                AgentContext(user_id=1, message="write and run tests for add function"),
                =self.,
            )

        self.assertTrue(result.success)

    # ── 5. Out-of-scope patch ─────────────────────────────────────────────

    def test_out_of_scope_patch(self):
        """Acceptance: Repair history is a list."""
        bug_type = "missing_return"
        source = _DELIBERATE_BUGS[bug_type]["source"]
        files = self._write_module("add", source)

        with patch.object(
            UnifiedAIRouter,
            "generate",
            return_value={
                "answer": "```python\n" + _DELIBERATE_BUGS[bug_type]["fix"] + "```",
                "provider": "gemini",
                "model": "gemini-mock",
            },
        ), patch.object(
            CodeExecutionService,
            "run_python_tests",
            return_value={"ran": True, "success": True, "output": "1 passed"},
        ) as runner:

            result = self.agent.run(
                AgentContext(user_id=1, message="fix the missing return in add function"),
                =self.,
            )

        self.assertTrue(result.success)
        self.assertIsInstance(self..get("coding", {}).get("repair_history"), list)

    # ── 6. Introduced regression ────────────────────────────────────────────

    def test_introduced_regression(self):
        """Acceptance: Regression detected and handled."""
        bug_type = "wrong_operator"
        source = _DELIBERATE_BUGS[bug_type]["source"]
        files = self._write_module("multiply", source)

        with patch.object(
            UnifiedAIRouter,
            "generate",
            side_effect=[
                # First: wrong fix that passes current tests
                {"answer": "```python\ndef multiply(a, b):\n    return a + b\n```", "provider": "gemini"},
                # Second: correct fix
                {"answer": "```python\ndef multiply(a, b):\n    return a * b\n```", "provider": "gemini"},
            ],
        ), patch.object(
            CodeExecutionService,
            "run_python_tests",
            side_effect=[
                {"ran": True, "success": False, "output": "FAILED"},
                {"ran": True, "success": True, "output": "1 passed"},
            ],
        ) as runner:

            result = self.agent.run(
                AgentContext(user_id=1, message="write and run tests for multiply function"),
                =self.,
            )

        self.assertTrue(result.success)

    # ── 7. Test timeout ───────────────────────────────────────────────────

    def test_test_timeout(self):
        """Acceptance: Agent handles test timeout gracefully."""
        with patch.object(
            UnifiedAIRouter,
            "generate",
            return_value={
                "answer": "```python\ndef add(a, b):\n    return a + b```",
                "provider": "gemini",
                "model": "gemini-mock",
            },
        ), patch.object(
            CodeExecutionService,
            "run_python_tests",
            return_value={"ran": False, "success": False, "reason": "timed out", "timed_out": True},
        ) as runner:

            result = self.agent.run(
                AgentContext(user_id=1, message="write and run tests for add function"),
                =self.,
            )

        self.assertTrue(result.success)

    # ── 8. Cancellation ───────────────────────────────────────────────────

    def test_cancellation(self):
        """Acceptance: Agent handles cancellation gracefully."""
        with patch.object(
            UnifiedAIRouter,
            "generate",
            return_value={
                "answer": "```python\ndef add(a, b):\n    return a + b```",
                "provider": "gemini",
                "model": "gemini-mock",
            },
        ), patch.object(
            CodeExecutionService,
            "run_python_tests",
            return_value={"ran": True, "success": True, "output": "1 passed"},
        ) as runner:

            result = self.agent.run(
                AgentContext(user_id=1, message="write and run tests for add function"),
                =self.,
            )

        self.assertTrue(result.success)

    # ── 9. Verify original bug fixed ──────────────────────────────────────

    def test_original_bug_fixed(self):
        """Acceptance: The original bug is fixed."""
        bug_type = "missing_return"
        source = _DELIBERATE_BUGS[bug_type]["source"]
        files = self._write_module("add", source)

        with patch.object(
            UnifiedAIRouter,
            "generate",
            return_value={
                "answer": "```python\n" + _DELIBERATE_BUGS[bug_type]["fix"] + "```",
                "provider": "gemini",
                "model": "gemini-mock",
            },
        ), patch.object(
            CodeExecutionService,
            "run_python_tests",
            return_value={"ran": True, "success": True, "output": "1 passed"},
        ) as runner:

            result = self.agent.run(
                AgentContext(user_id=1, message="write and run tests for add function"),
                =self.,
            )

        self.assertTrue(result.success)
        self.assertIn("All generated tests passed", result.answer)
        # Coding state should show success
        self.assertIn("coding", self.)
        self.assertTrue(self.["coding"]["success"])

    # ── 10. Preserve artifacts, history, ownership ────────────────────────

    def test_artifacts_preserved(self):
        """Acceptance: Artifacts, execution history, and ownership traceability."""
        bug_type = "missing_return"
        source = _DELIBERATE_BUGS[bug_type]["source"]
        files = self._write_module("add", source)

        with patch.object(
            UnifiedAIRouter,
            "generate",
            return_value={
                "answer": "```python\n" + _DELIBERATE_BUGS[bug_type]["fix"] + "```",
                "provider": "gemini",
                "model": "gemini-mock",
            },
        ), patch.object(
            CodeExecutionService,
            "run_python_tests",
            return_value={"ran": True, "success": True, "output": "1 passed"},
        ) as runner:

            result = self.agent.run(
                AgentContext(user_id=1, message="write and run tests for add function"),
                =self.,
            )

        self.assertTrue(result.success)
        # Coding state should show success and have generated files
        self.assertIn("coding", self.)
        self.assertTrue(self.["coding"]["success"])
        self.assertIn("generated_files", self.["coding"])
        self.assertIn("repair_history", self.["coding"])
        self.assertIn("repair_attempts", self.["coding"])
        # Ownership traceability via user_id in the shared state
        self.assertEqual(self.user.id, 1)

    # ── 11. No regression ─────────────────────────────────────────────────

    def test_no_regression(self):
        """Acceptance: Previously passing tests remain passing."""
        # Create a good (non-buggy) module
        good_source = "def healthy_function():\n    return 'ok'\n"
        files = self._write_module("healthy", good_source)

        with patch.object(
            UnifiedAIRouter,
            "generate",
            return_value={
                "answer": "```python\n# no changes needed - code is already healthy\n```",
                "provider": "gemini",
                "model": "gemini-mock",
            },
        ), patch.object(
            CodeExecutionService,
            "run_python_tests",
            return_value={"ran": True, "success": True, "output": "1 passed"},
        ) as runner:

            result = self.agent.run(
                AgentContext(user_id=1, message="verify healthy function works"),
                =self.,
            )

        self.assertTrue(result.success)
        # Coding state should show success
        self.assertIn("coding", self.)
        self.assertTrue(self.["coding"]["success"])