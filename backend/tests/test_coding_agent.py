import os
import sys
import threading
import time
import unittest
from typing import Any, Dict
from unittest.mock import patch

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from config import Config  # noqa: E402

Config.SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
Config.JWT_SECRET_KEY = "test-jwt-secret-key-for-unit-tests"
Config.SECRET_KEY = "test-secret-key"

from app.agents.ai_router import UnifiedAIRouter  # noqa: E402
from app.agents.multi_agent.agent_context import AgentContext  # noqa: E402
from app.agents.multi_agent.specialized.coding_agent import (  # noqa: E402
    CodingAgent,
)
from app.services.code_execution_service import (  # noqa: E402
    CodeExecutionError,
    CodeExecutionService,
    DEFAULT_TIMEOUT_SECONDS,
)

GOOD_ANSWER = """Here is the implementation.

```python
def add(a, b):
    return a + b
```

And the tests:

```python
from solution import add

def test_add():
    assert add(2, 3) == 5
```
"""

FIX_ANSWER = """The bug is an operator typo.

```python
def add(a, b):
    return a + b
```
"""


def context(message="write and run tests for an add function"):
    return AgentContext(user_id=1, message=message)


class CodingAgentTests(unittest.TestCase):
    def setUp(self):
        self.agent = CodingAgent()

    def test_registration(self):
        self.assertEqual(self.agent.name, "coding")
        self.assertEqual(self.agent.config.display_name, "Coding Agent")
        self.assertIn("code_generation", self.agent.capabilities)
        self.assertIn("testing", self.agent.capabilities)
        self.assertIn("model", self.agent.config.permissions)
        self.assertIn("model_router", self.agent.config.supported_tools)

    def test_generates_code_without_running(self):
        with patch.object(
            UnifiedAIRouter,
            "generate",
            return_value={
                "answer": GOOD_ANSWER,
                "provider": "gemini",
                "model": "gemini-mock",
            },
        ) as router, patch.object(
            CodeExecutionService, "run_python_tests"
        ) as runner:
            result = self.agent.run(context("write an add function"))

        self.assertTrue(result.success)
        self.assertEqual(result.tools_used, ["model_router"])
        self.assertEqual(
            result.data["generated_files"],
            ["solution.py", "test_generated.py"],
        )
        self.assertNotIn("test_run", result.data)
        runner.assert_not_called()
        self.assertIn("add(a, b)", result.answer)
        router.assert_called_once()

    def test_runs_tests_when_asked(self):
        with patch.object(
            UnifiedAIRouter,
            "generate",
            return_value={
                "answer": GOOD_ANSWER,
                "provider": "gemini",
                "model": "gemini-mock",
            },
        ), patch.object(
            CodeExecutionService,
            "run_python_tests",
            return_value={
                "ran": True,
                "success": True,
                "output": "1 passed",
            },
        ) as runner:
            result = self.agent.run(context("write and run the tests"))

        self.assertTrue(result.success)
        self.assertIn("test_runner", result.tools_used)
        self.assertTrue(result.data["test_run"]["success"])
        self.assertIn("All generated tests passed.", result.answer)
        runner.assert_called_once()
        files = runner.call_args[0][0]
        self.assertIn("solution.py", files)
        self.assertIn("test_generated.py", files)

    def test_failing_tests_trigger_fix_suggestion(self):
        self.agent.max_repairs = 0
        responses = [
            {
                "answer": GOOD_ANSWER,
                "provider": "gemini",
                "model": "gemini-mock",
            },
            {
                "answer": FIX_ANSWER,
                "provider": "gemini",
                "model": "gemini-mock",
            },
        ]
        with patch.object(
            UnifiedAIRouter, "generate", side_effect=responses
        ) as router, patch.object(
            CodeExecutionService,
            "run_python_tests",
            return_value={
                "ran": True,
                "success": False,
                "output": "FAILED test_generated.py - assert 6 == 5",
            },
        ):
            result = self.agent.run(context("write and run the tests"))

        self.assertEqual(router.call_count, 2)
        self.assertIn(
            "FAILED test_generated.py", router.call_args[0][0]
        )
        self.assertEqual(result.data["fix_suggestion"], FIX_ANSWER)
        self.assertIn("Suggested fix", result.answer)

    def test_no_test_block_skips_execution(self):
        answer = "```python\ndef add(a, b):\n    return a + b\n```"
        with patch.object(
            UnifiedAIRouter,
            "generate",
            return_value={"answer": answer, "provider": "gemini"},
        ), patch.object(
            CodeExecutionService, "run_python_tests"
        ) as runner:
            result = self.agent.run(context("run this code"))

        runner.assert_not_called()
        self.assertEqual(
            result.data["generated_files"], ["solution.py"]
        )

    def test_solution_is_named_after_the_module_tests_import(self):
        answer = (
            "```python\n"
            "import re\n\n"
            "def slugify(text):\n"
            "    return re.sub(r'\\s+', '-', text.strip().lower())\n"
            "```\n"
            "```python\n"
            "from slugify import slugify\n\n"
            "def test_slugify():\n"
            "    assert slugify(' A B ') == 'a-b'\n"
            "```\n"
        )
        blocks = self.agent._extract_code_blocks(answer)
        files = self.agent._files_from_blocks(blocks)

        self.assertEqual(
            sorted(files), ["slugify.py", "test_generated.py"]
        )

        # A stdlib/third-party import must not shadow the real package.
        blocks = self.agent._extract_code_blocks(
            "```python\ndef helper():\n    return 1\n```\n"
            "```python\nfrom requests import get\n\n"
            "def test_helper():\n    assert helper() == 1\n```\n"
        )
        files = self.agent._files_from_blocks(blocks)
        self.assertIn("solution.py", files)
        self.assertNotIn("requests.py", files)

    def test_non_python_blocks_are_not_run(self):
        answer = (
            "```javascript\nfunction add(a, b) { return a + b; }\n```\n"
            "```javascript\nfunction test_add() {}\n```"
        )
        with patch.object(
            UnifiedAIRouter,
            "generate",
            return_value={"answer": answer, "provider": "gemini"},
        ), patch.object(
            CodeExecutionService, "run_python_tests"
        ) as runner:
            result = self.agent.run(context("run the tests"))

        runner.assert_not_called()
        self.assertEqual(result.data["generated_files"], [])

    def test_self_repair_loop_recovers(self):
        responses = [
            {"answer": GOOD_ANSWER, "provider": "gemini"},
            {"answer": FIX_ANSWER, "provider": "gemini"},
        ]
        with patch.object(
            UnifiedAIRouter, "generate", side_effect=responses
        ) as router, patch.object(
            CodeExecutionService,
            "run_python_tests",
            side_effect=[
                {"ran": True, "success": False, "output": "FAILED assert 6 == 5"},
                {"ran": True, "success": True, "output": "1 passed"},
            ],
        ) as runner:
            result = self.agent.run(context("write and run the tests"))

        self.assertEqual(runner.call_count, 2)
        self.assertEqual(router.call_count, 2)
        self.assertEqual(result.data["repair_attempts"], 1)
        self.assertEqual(len(result.data["repair_history"]), 1)
        self.assertTrue(result.data["repair_history"][0]["applied_to"])
        self.assertTrue(result.data["test_run"]["success"])
        self.assertIn("after 1 repair", result.answer)

    def test_self_repair_limit(self):
        self.agent.max_repairs = 1
        responses = [
            {"answer": GOOD_ANSWER, "provider": "gemini"},
            {"answer": FIX_ANSWER, "provider": "gemini"},
        ]
        with patch.object(
            UnifiedAIRouter, "generate", side_effect=responses
        ) as router, patch.object(
            CodeExecutionService,
            "run_python_tests",
            return_value={
                "ran": True,
                "success": False,
                "output": "FAILED",
            },
        ) as runner:
            result = self.agent.run(context("write and run the tests"))

        self.assertEqual(runner.call_count, 2)
        self.assertEqual(router.call_count, 2)
        self.assertEqual(result.data["repair_attempts"], 1)
        self.assertIn("still failing", result.answer)

    def test_self_repair_stops_without_a_code_fix(self):
        responses = [
            {"answer": GOOD_ANSWER, "provider": "gemini"},
            {"answer": "Just prose, no code block.", "provider": "gemini"},
        ]
        with patch.object(
            UnifiedAIRouter, "generate", side_effect=responses
        ) as router, patch.object(
            CodeExecutionService,
            "run_python_tests",
            return_value={"ran": True, "success": False, "output": "FAILED"},
        ) as runner:
            result = self.agent.run(context("write and run the tests"))

        self.assertEqual(runner.call_count, 1)
        self.assertEqual(router.call_count, 2)
        self.assertEqual(result.data["repair_history"], [])

    def test_repository_context_is_included(self):
        import tempfile

        with tempfile.TemporaryDirectory() as repo:
            os.makedirs(os.path.join(repo, "app"))
            with open(
                os.path.join(repo, "app", "auth.py"),
                "w",
                encoding="utf-8",
            ) as handle:
                handle.write("def login():\n    return 'token'\n")

            with patch.object(
                UnifiedAIRouter,
                "generate",
                return_value={"answer": "ok", "provider": "gemini"},
            ) as router:
                self.agent.run(
                    AgentContext(
                        user_id=1,
                        message="explain the login flow in auth",
                        metadata={"repository_path": repo},
                    )
                )

        prompt = router.call_args[0][0]
        self.assertIn("Relevant repository files", prompt)
        self.assertIn("=== FILE: app/auth.py ===", prompt)
        self.assertIn("def login", prompt)

    def test_project_structure_from_metadata(self):
        with patch.object(
            UnifiedAIRouter,
            "generate",
            return_value={"answer": "ok", "provider": "gemini"},
        ) as router:
            self.agent.run(
                AgentContext(
                    user_id=1,
                    message="where is the entry point?",
                    metadata={"project_structure": "app/\n  main.py"},
                )
            )

        self.assertIn("app/", router.call_args[0][0])
        self.assertIn("main.py", router.call_args[0][0])


class CodeExecutionServiceTests(unittest.TestCase):
    def test_passing_tests(self):
        result = CodeExecutionService.run_python_tests({
            "solution.py": "def add(a, b):\n    return a + b\n",
            "test_solution.py": (
                "from solution import add\n\n"
                "def test_add():\n    assert add(2, 3) == 5\n"
            ),
        })

        self.assertTrue(result["ran"])
        self.assertTrue(result["success"])
        self.assertEqual(result["test_file"], "test_solution.py")
        self.assertIn("1 passed", result["output"])

    def test_failing_tests(self):
        result = CodeExecutionService.run_python_tests({
            "solution.py": "def add(a, b):\n    return a - b\n",
            "test_solution.py": (
                "from solution import add\n\n"
                "def test_add():\n    assert add(2, 3) == 5\n"
            ),
        })

        self.assertTrue(result["ran"])
        self.assertFalse(result["success"])
        self.assertNotEqual(result["exit_code"], 0)
        self.assertIn("assert", result["output"])

    def test_timeout(self):
        result = CodeExecutionService.run_python_tests(
            {
                "test_slow.py": (
                    "import time\n\n"
                    "def test_slow():\n    time.sleep(5)\n"
                ),
            },
            timeout_seconds=1,
        )

        self.assertTrue(result["ran"])
        self.assertFalse(result["success"])
        self.assertTrue(result["timed_out"])

    def test_unsafe_names_and_limits(self):
        with self.assertRaises(CodeExecutionError):
            CodeExecutionService.run_python_tests({
                "../evil.py": "print('x')",
            })
        with self.assertRaises(CodeExecutionError):
            CodeExecutionService.run_python_tests({})
        with self.assertRaises(CodeExecutionError):
            CodeExecutionService.run_python_tests({
                f"file_{index}.py": "x = 1"
                for index in range(20)
            })

    def test_no_test_file(self):
        result = CodeExecutionService.run_python_tests({
            "solution.py": "x = 1\n",
        })

        self.assertFalse(result["ran"])
        self.assertIn("No test file", result["reason"])

    def test_environment_is_sanitized(self):
        os.environ["GEMINI_API_KEY"] = "secret-key"
        os.environ["DATABASE_URL"] = "mysql://secret"
        try:
            result = CodeExecutionService.run_python_tests({
                "test_env.py": (
                    "import os\n\n"
                    "def test_no_secrets():\n"
                    "    assert 'GEMINI_API_KEY' not in os.environ\n"
                    "    assert 'DATABASE_URL' not in os.environ\n"
                ),
            })
        finally:
            os.environ.pop("GEMINI_API_KEY", None)
            os.environ.pop("DATABASE_URL", None)

        self.assertTrue(result["success"], result["output"])


class CodeExecutionServiceLimitTests(unittest.TestCase):
    def test_result_reports_resource_limits(self):
        result = CodeExecutionService.run_python_tests(
            {
                "solution.py": "def add(a, b):\n    return a + b\n",
                "test_solution.py": (
                    "from solution import add\n\n"
                    "def test_add():\n    assert add(2, 3) == 5\n"
                ),
            },
            cpu_seconds=5,
            memory_bytes=64 * 1024 * 1024,
        )

        self.assertTrue(result["ran"])
        self.assertTrue(result["success"])
        self.assertEqual(result["cpu_seconds"], 5)
        self.assertEqual(result["memory_bytes"], 64 * 1024 * 1024)

    def test_default_limits_do_not_break_execution(self):
        result = CodeExecutionService.run_python_tests(
            {
                "test_ok.py": "def test_ok():\n    assert True\n",
            }
        )

        self.assertTrue(result["ran"])
        self.assertTrue(result["success"])
        self.assertEqual(result["cpu_seconds"], DEFAULT_TIMEOUT_SECONDS)


class CodingAgentApprovalAndAuditTests(unittest.TestCase):
    def setUp(self):
        from config import Config

        Config.SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
        Config.JWT_SECRET_KEY = "test-jwt-secret-key-for-unit-tests"
        Config.SECRET_KEY = "test-secret-key"

        from app import create_app
        from app.models import User
        from app.services.approval_service import ApprovalService
        from extensions import db

        self.ApprovalService = ApprovalService
        self.db = db

        self.app = create_app()
        self.app.config.update(
            TESTING=True,
            SQLALCHEMY_DATABASE_URI="sqlite:///:memory:",
            JWT_SECRET_KEY="test-jwt-secret-key-for-unit-tests",
            SECRET_KEY="test-secret-key",
            CODING_AGENT_REQUIRE_APPROVAL=True,
            AGENT_HUMAN_APPROVAL_ENABLED=True,
            AGENT_APPROVAL_TIMEOUT_SECONDS=3,
        )
        self.ctx = self.app.app_context()
        self.ctx.push()
        db.drop_all()
        db.create_all()
        ApprovalService.reset()

        self.user = User(
            name="alice",
            email="alice@example.com",
            password_hash="hashed",
            is_active=True,
        )
        db.session.add(self.user)
        db.session.commit()

        self.agent = CodingAgent()

    def tearDown(self):
        self.ApprovalService.reset()
        self.db.session.remove()
        self.db.drop_all()
        self.ctx.pop()

    def _resolve_pending_later(self, user_id, decision="approve", delay=0.05):
        def worker():
            deadline = time.monotonic() + 5.0
            while time.monotonic() < deadline:
                pending = self.ApprovalService.pending(user_id)
                if pending:
                    self.ApprovalService.resolve(
                        pending[0]["approval_id"], user_id, decision
                    )
                    return
                time.sleep(delay)

        thread = threading.Thread(target=worker)
        thread.start()
        return thread

    def _audit_counts(self, action, status=None):
        from app.models.audit_log import AuditLog

        query = AuditLog.query.filter_by(
            user_id=self.user.id, category="code", action=action
        )
        if status is not None:
            query = query.filter_by(status=status)
        return query.all()

    def test_approval_granted_executes_tests_and_audits(self):
        thread = self._resolve_pending_later(self.user.id, "approve")
        try:
            with patch.object(
                UnifiedAIRouter,
                "generate",
                return_value={
                    "answer": GOOD_ANSWER,
                    "provider": "gemini",
                    "model": "gemini-mock",
                },
            ), patch.object(
                CodeExecutionService,
                "run_python_tests",
                return_value={"ran": True, "success": True, "output": "1 passed"},
            ) as runner:
                result = self.agent.run(
                    AgentContext(
                        user_id=self.user.id,
                        message="write and run the tests",
                    )
                )
            thread.join(5)
        finally:
            thread.join(5)

        self.assertTrue(result.success)
        self.assertTrue(result.data["test_run"]["success"])
        self.assertIn("All generated tests passed", result.answer)
        runner.assert_called_once()

        self.assertEqual(
            len(self._audit_counts("code_generation", "success")), 1
        )
        executions = self._audit_counts("code_execution", "success")
        self.assertEqual(len(executions), 1)
        self.assertTrue(executions[0].details["success"])

    def test_approval_denied_skips_execution_and_audits_denial(self):
        thread = self._resolve_pending_later(self.user.id, "deny")
        try:
            with patch.object(
                UnifiedAIRouter,
                "generate",
                return_value={
                    "answer": GOOD_ANSWER,
                    "provider": "gemini",
                    "model": "gemini-mock",
                },
            ), patch.object(CodeExecutionService, "run_python_tests") as runner:
                result = self.agent.run(
                    AgentContext(
                        user_id=self.user.id,
                        message="write and run the tests",
                    )
                )
            thread.join(5)
        finally:
            thread.join(5)

        self.assertTrue(result.success)
        self.assertIn("Test execution skipped", result.answer)
        self.assertIn("test_run_skipped", result.data)
        runner.assert_not_called()

        self.assertEqual(
            len(self._audit_counts("code_generation", "success")), 1
        )
        denials = self._audit_counts("code_execution", "denied")
        self.assertEqual(len(denials), 1)
        self.assertEqual(denials[0].details["decision"], "denied")

    def test_code_generation_is_audited_without_execution(self):
        with patch.object(
            UnifiedAIRouter,
            "generate",
            return_value={
                "answer": GOOD_ANSWER,
                "provider": "gemini",
                "model": "gemini-mock",
            },
        ), patch.object(CodeExecutionService, "run_python_tests") as runner:
            result = self.agent.run(
                AgentContext(
                    user_id=self.user.id, message="write an add function"
                )
            )

        self.assertTrue(result.success)
        self.assertNotIn("test_run", result.data)
        runner.assert_not_called()

        self.assertEqual(
            len(self._audit_counts("code_generation", "success")), 1
        )
        self.assertEqual(len(self._audit_counts("code_execution")), 0)


class CodingAgentPersistenceTests(unittest.TestCase):
    def setUp(self):
        from config import Config

        Config.SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
        Config.JWT_SECRET_KEY = "test-jwt-secret-key-for-unit-tests"
        Config.SECRET_KEY = "test-secret-key"

        from app import create_app
        from app.models import User
        from app.services.approval_service import ApprovalService
        from extensions import db

        self.ApprovalService = ApprovalService
        self.db = db

        self.app = create_app()
        self.app.config.update(
            TESTING=True,
            SQLALCHEMY_DATABASE_URI="sqlite:///:memory:",
            JWT_SECRET_KEY="test-jwt-secret-key-for-unit-tests",
            SECRET_KEY="test-secret-key",
            CODING_AGENT_REQUIRE_APPROVAL=False,
            AGENT_HUMAN_APPROVAL_ENABLED=True,
        )
        self.ctx = self.app.app_context()
        self.ctx.push()
        db.drop_all()
        db.create_all()
        ApprovalService.reset()

        self.user = User(
            name="alice",
            email="alice@example.com",
            password_hash="hashed",
            is_active=True,
        )
        db.session.add(self.user)
        db.session.commit()

        self.agent = CodingAgent()

    def tearDown(self):
        self.ApprovalService.reset()
        self.db.session.remove()
        self.db.drop_all()
        self.ctx.pop()

    def test_coding_state_saved_to_shared_state(self):
        shared_state: Dict[str, Any] = {}
        context = AgentContext(
            user_id=self.user.id,
            message="write and run the tests",
            shared_state=shared_state,
        )

        with patch.object(
            UnifiedAIRouter,
            "generate",
            return_value={
                "answer": GOOD_ANSWER,
                "provider": "gemini",
                "model": "gemini-mock",
            },
        ), patch.object(
            CodeExecutionService,
            "run_python_tests",
            return_value={"ran": True, "success": True, "output": "1 passed"},
        ):
            result = self.agent.run(context)

        self.assertTrue(result.success)
        self.assertIn("coding", shared_state)
        state = shared_state["coding"]
        self.assertEqual(
            sorted(state["generated_files"]),
            ["solution.py", "test_generated.py"],
        )
        self.assertTrue(state["success"])
        self.assertEqual(state["repair_attempts"], 0)
        self.assertEqual(state["repair_history"], [])

    def test_coding_state_loaded_on_subsequent_run(self):
        shared_state: Dict[str, Any] = {
            "coding": {
                "generated_files": ["old_solution.py"],
                "test_run": {"ran": True, "success": False},
                "repair_history": [{"attempt": 1, "applied_to": ["old_solution.py"]}],
                "repair_attempts": 1,
                "fix_attempted": True,
                "success": False,
            }
        }
        context = AgentContext(
            user_id=self.user.id,
            message="write and run the tests",
            shared_state=shared_state,
        )

        with patch.object(
            UnifiedAIRouter,
            "generate",
            return_value={
                "answer": GOOD_ANSWER,
                "provider": "gemini",
                "model": "gemini-mock",
            },
        ), patch.object(
            CodeExecutionService,
            "run_python_tests",
            return_value={"ran": True, "success": True, "output": "1 passed"},
        ):
            result = self.agent.run(context)

        self.assertTrue(result.success)
        # Prior state should be preserved/overwritten by the new run.
        state = shared_state["coding"]
        self.assertEqual(
            sorted(state["generated_files"]),
            ["solution.py", "test_generated.py"],
        )
        self.assertTrue(state["success"])

    def test_coding_state_not_saved_without_files(self):
        shared_state: Dict[str, Any] = {}
        context = AgentContext(
            user_id=self.user.id,
            message="just explain something",
            shared_state=shared_state,
        )

        with patch.object(
            UnifiedAIRouter,
            "generate",
            return_value={"answer": "Just prose.", "provider": "gemini"},
        ):
            result = self.agent.run(context)

        self.assertTrue(result.success)
        self.assertNotIn("coding", shared_state)


class CodeExecutionToolRegistryTests(unittest.TestCase):
    def test_code_execution_tool_is_registered(self):
        from app.tools.tool_registry import get_tool, list_tools

        tool = get_tool("code_execution")
        self.assertIsNotNone(tool)
        self.assertEqual(tool["permission"], "write")
        self.assertTrue(tool["requires_confirmation"])
        self.assertIsNotNone(tool["handler"])
        self.assertIn("files", tool["input_schema"]["properties"])
        self.assertEqual(
            tool["input_schema"]["required"], ["files"]
        )
        self.assertFalse(tool["input_schema"].get("additionalProperties", True))

        names = [t["name"] for t in list_tools()]
        self.assertIn("code_execution", names)

    def test_code_execution_tool_requires_confirmation(self):
        from app.tools.tool_registry import get_tool

        tool = get_tool("code_execution")
        self.assertTrue(tool["requires_confirmation"])

    def test_execute_code_execution_tool(self):
        from app.tools.tool_registry import execute_tool

        with patch.object(
            CodeExecutionService,
            "run_python_tests",
            return_value={"ran": True, "success": True, "output": "1 passed"},
        ) as runner:
            result = execute_tool(
                "code_execution",
                {
                    "files": {
                        "solution.py": "def add(a, b):\n    return a + b\n",
                        "test_solution.py": (
                            "from solution import add\n\n"
                            "def test_add():\n    assert add(2, 3) == 5\n"
                        ),
                    },
                    "timeout_seconds": 30,
                },
            )

        self.assertTrue(result["ran"])
        self.assertTrue(result["success"])
        runner.assert_called_once()
        call_args = runner.call_args[0][0]
        self.assertIn("solution.py", call_args)
        self.assertIn("test_solution.py", call_args)

    def test_execute_unknown_tool_raises_keyerror(self):
        from app.tools.tool_registry import execute_tool

        with self.assertRaises(KeyError):
            execute_tool("nonexistent_tool", {})


if __name__ == "__main__":
    unittest.main()
