"""Coding specialist: structure, generation, errors, fixes, tests, runs.

Reuses the existing model router for generation/analysis and the
:class:`CodeExecutionService` to run generated pytest files in an isolated
temporary environment.
"""

from __future__ import annotations

import logging
import re
from typing import Any, Dict, List, Optional

from app.agents.multi_agent.agent_config import AgentConfig
from app.agents.multi_agent.agent_context import AgentContext
from app.agents.multi_agent.agent_result import AgentResult
from app.agents.multi_agent.base_agent import BaseAgent

logger = logging.getLogger(__name__)

MAX_PROJECT_STRUCTURE_CHARS = 4000
MAX_CODE_BLOCKS = 8
MAX_FILE_CHARS = 20000
MAX_PROMPT_CONTEXT_CHARS = 8000
MAX_TEST_OUTPUT_IN_ANSWER = 1200
DEFAULT_MAX_REPAIRS = 2

# Key under which coding task state is stored in the shared blackboard so a
# later supervisor turn (or a resumed run) can pick up where the agent left off.
CODING_STATE_KEY = "coding"

_CODE_BLOCK = re.compile(
    r"```([A-Za-z0-9_+-]*)\n(.*?)```", re.DOTALL
)
_RUN_INTENT = re.compile(
    r"\b(run|execute|verify|check|validate)\b", re.IGNORECASE
)
_PYTHON_LANGUAGES = {"", "python", "py", "python3"}


def _looks_like_tests(code: str) -> bool:
    return (
        "def test_" in code
        or "import pytest" in code
        or "unittest" in code
    )


class CodingAgent(BaseAgent):
    """Generates code and tests and can run them in isolation."""

    def __init__(self):
        super().__init__(AgentConfig(
            name="coding",
            role="general",
            display_name="Coding Agent",
            description=(
                "Understands project structure, generates code and tests, "
                "analyzes errors and suggests fixes using the existing model "
                "router and isolated test execution."
            ),
            capabilities=[
                "code_generation",
                "debugging",
                "testing",
                "code_explanation",
            ],
            match_keywords=[
                "code",
                "python",
                "javascript",
                "react",
                "function",
                "error",
                "bug",
                "debug",
                "refactor",
                "implement",
                "write",
                "explain",
            ],
            allowed_tools=["model_router", "calculator"],
            permissions=["model", "tools"],
            priority=3,
        ))

        # Bounded self-repair: run tests, fix, re-run.
        self.max_repairs = DEFAULT_MAX_REPAIRS

    # ------------------------------------------------------------------
    # Project structure
    # ------------------------------------------------------------------
    @staticmethod
    def _project_structure(context: AgentContext) -> str:
        raw = context.metadata.get("project_structure")
        if isinstance(raw, str) and raw.strip():
            return raw.strip()[:MAX_PROJECT_STRUCTURE_CHARS]
        if isinstance(raw, (list, tuple)):
            return "\n".join(str(item) for item in raw)[
                :MAX_PROJECT_STRUCTURE_CHARS
            ]

        if context.conversation_id is None:
            return ""

        try:
            from app.models import DocumentSession, UploadedFile

            files = (
                UploadedFile.query
                .join(
                    DocumentSession,
                    DocumentSession.uploaded_file_id == UploadedFile.id,
                )
                .filter(
                    DocumentSession.conversation_id
                    == context.conversation_id,
                    UploadedFile.user_id == context.user_id,
                )
                .all()
            )
        except Exception:
            logger.debug("Could not load project files", exc_info=True)
            return ""

        return "\n".join(
            f"- {item.original_filename} "
            f"({item.file_extension or item.mime_type or 'file'}, "
            f"{item.size_bytes} bytes)"
            for item in files
        )[:MAX_PROJECT_STRUCTURE_CHARS]

    # ------------------------------------------------------------------
    # Prompt and code extraction
    # ------------------------------------------------------------------
    @staticmethod
    def _repository_context(
        context: AgentContext, limit: int = 2400
    ) -> str:
        """Bounded cross-file context when a repository path is provided."""
        root = context.metadata.get("repository_path")
        if not isinstance(root, str) or not root.strip():
            return ""

        try:
            from app.services.repository_service import RepositoryService

            service = RepositoryService(root)
            service.index()
            selected = service.select(context.message, limit=5)
            return service.build_context(
                [item["path"] for item in selected],
                char_limit=limit,
            )
        except Exception:
            logger.debug("Repository context unavailable", exc_info=True)
            return ""

    def _build_prompt(self, context: AgentContext, structure: str) -> str:
        parts = [
            "You are ChatGenius AI's coding agent.",
            "Responsibilities: understand the project structure, generate "
            "code, analyze errors, suggest fixes and generate tests.",
            "Return complete, runnable code in fenced blocks. Put pytest "
            "tests in a separate block whose file defines test_ functions.",
        ]

        if structure:
            parts.append(f"Project structure:\n{structure}")

        repository_context = self._repository_context(context)
        if repository_context:
            parts.append(
                "Relevant repository files "
                f"(read-only context):\n{repository_context}"
            )

        if context.document_context:
            parts.append(
                "Document excerpts:\n"
                + context.document_context[:MAX_PROMPT_CONTEXT_CHARS]
            )

        history = context.history_text()
        if history:
            parts.append(f"Recent conversation:\n{history}")

        parts.append(f"User request:\n{context.message}")
        return "\n\n".join(parts)

    @staticmethod
    def _extract_code_blocks(answer: str) -> List[Dict[str, Any]]:
        blocks = []
        for match in _CODE_BLOCK.finditer(answer or ""):
            language = (match.group(1) or "").lower()
            code = match.group(2)
            if not code.strip():
                continue
            blocks.append({
                "language": language or "text",
                "code": code,
            })
            if len(blocks) >= MAX_CODE_BLOCKS:
                break
        return blocks

    @staticmethod
    def _local_import_targets(
        test_code: str, solution_code: str
    ) -> List[str]:
        """Modules the tests import that the solution actually defines."""
        import sys as _sys

        targets: List[str] = []
        pattern = re.compile(
            r"^\s*from\s+([A-Za-z_]\w*)\s+import\s+([^\n#]+)",
            re.MULTILINE,
        )

        for match in pattern.finditer(test_code or ""):
            module = match.group(1)
            if module in _sys.stdlib_module_names:
                continue
            if module in {"pytest", "unittest"}:
                continue

            symbols = [
                part.strip().split(" as ")[0].strip()
                for part in match.group(2).split(",")
            ]
            if any(
                symbol
                and symbol != "*"
                and re.search(
                    rf"\b(?:def|class)\s+{re.escape(symbol)}\b",
                    solution_code or "",
                )
                for symbol in symbols
            ):
                if module not in targets:
                    targets.append(module)

        return targets

    @classmethod
    def _files_from_blocks(
        cls,
        blocks: List[Dict[str, Any]],
    ) -> Dict[str, str]:
        python_blocks = [
            block
            for block in blocks
            if block["language"] in _PYTHON_LANGUAGES
        ]
        test_blocks = [
            block
            for block in python_blocks
            if _looks_like_tests(block["code"])
        ]
        solution_blocks = [
            block
            for block in python_blocks
            if not _looks_like_tests(block["code"])
        ]

        files: Dict[str, str] = {}

        # Tests usually import the implementation by its real module name, so
        # name the first implementation file after the module the tests use.
        preferred_module = None
        if test_blocks and solution_blocks:
            combined_tests = "\n".join(
                block["code"] for block in test_blocks
            )
            targets = cls._local_import_targets(
                combined_tests, solution_blocks[0]["code"]
            )
            preferred_module = next(
                (target for target in targets if target not in files),
                None,
            )

        for index, block in enumerate(solution_blocks, start=1):
            if index == 1 and preferred_module:
                name = f"{preferred_module}.py"
            elif index == 1:
                name = "solution.py"
            else:
                name = f"module_{index}.py"
            files[name] = block["code"][:MAX_FILE_CHARS]

        for index, block in enumerate(test_blocks, start=1):
            name = (
                "test_generated.py"
                if index == 1
                else f"test_generated_{index}.py"
            )
            files[name] = block["code"][:MAX_FILE_CHARS]

        return files

    # ------------------------------------------------------------------
    # Test execution and fix suggestion
    # ------------------------------------------------------------------
    @staticmethod
    def _should_run_tests(
        context: AgentContext, files: Dict[str, str]
    ) -> bool:
        from flask import current_app, has_app_context

        if has_app_context() and not current_app.config.get(
            "CODING_AGENT_RUN_TESTS", True
        ):
            return False

        if context.metadata.get("run_tests") is True:
            return True

        has_tests = any(name.startswith("test_") for name in files)
        return has_tests and bool(_RUN_INTENT.search(context.message))

    @staticmethod
    def _run_tests(files: Dict[str, str]) -> Dict[str, Any]:
        from flask import current_app, has_app_context

        from app.services.code_execution_service import (
            CodeExecutionError,
            CodeExecutionService,
        )

        timeout = 30
        if has_app_context():
            timeout = int(
                current_app.config.get(
                    "CODING_AGENT_TEST_TIMEOUT", 30
                )
            )

        try:
            return CodeExecutionService.run_python_tests(
                files, timeout_seconds=timeout
            )
        except CodeExecutionError as error:
            return {
                "ran": False,
                "success": False,
                "reason": str(error),
            }

    # ------------------------------------------------------------------
    # Approval gate and audit trail for code execution
    # ------------------------------------------------------------------
    @staticmethod
    def _audit_log(
        user_id: int,
        category: str,
        action: str,
        status: str,
        details: Optional[Dict[str, Any]] = None,
    ) -> None:
        """Write an immutable audit record when a Flask app context exists.

        Safe to call outside a request (tests, standalone scripts): it is a
        no-op without an app context and never raises.
        """
        from flask import has_app_context

        if not has_app_context():
            return
        try:
            from app.extensions import db
            from app.models.audit_log import AuditLog

            db.session.add(
                AuditLog(
                    user_id=int(user_id),
                    category=category,
                    action=action,
                    status=status,
                    details=details or {},
                )
            )
            db.session.commit()
        except Exception:  # pragma: no cover - defensive
            logger.debug("Coding agent audit log skipped", exc_info=True)
            try:
                from app.extensions import db

                db.session.rollback()
            except Exception:  # pragma: no cover - defensive
                pass

    @staticmethod
    def _code_execution_requires_approval(context: AgentContext) -> bool:
        from flask import current_app, has_app_context

        if not has_app_context():
            return False
        return bool(
            current_app.config.get("CODING_AGENT_REQUIRE_APPROVAL", True)
        )

    def _request_code_execution_approval(
        self,
        context: AgentContext,
        files: Dict[str, str],
        timeout: int,
    ) -> Dict[str, Any]:
        """Ask the file owner to approve executing generated code.

        Mirrors the browser download approval flow: a timeout is a denial, and
        the tool never runs on silence.
        """
        from app.services.approval_service import ApprovalService

        if not ApprovalService.enabled():
            return {
                "approved": True,
                "decision": "approved",
                "reason": "approval disabled",
            }

        details: Dict[str, Any] = {
            "tool_name": "code_execution",
            "files": sorted(files),
            "timeout_seconds": timeout,
        }
        request = ApprovalService.open_request(
            user_id=context.user_id,
            tool_name="code_execution",
            arguments=details,
            conversation_id=context.conversation_id,
        )

        emit = context.metadata.get("emit")
        if callable(emit):
            emit(
                "approval_required",
                {
                    **request,
                    "message": "Approval required to execute generated code.",
                },
            )

        outcome = ApprovalService.wait_for(request["approval_id"])

        if callable(emit):
            emit(
                "approval_resolved",
                {
                    "approval_id": request["approval_id"],
                    "tool_name": "code_execution",
                    "approved": outcome.get("approved"),
                    "decision": outcome.get("decision"),
                    "reason": outcome.get("reason"),
                },
            )
        return outcome

    @staticmethod
    def _suggest_fix(
        context: AgentContext,
        answer: str,
        test_run: Dict[str, Any],
    ) -> str:
        from app.agents.ai_router import UnifiedAIRouter

        prompt = (
            "The generated code failed its tests. Analyze the failure and "
            "suggest a concise fix with a corrected code block.\n\n"
            f"Original request:\n{context.message}\n\n"
            f"Generated answer:\n{answer[:6000]}\n\n"
            f"Test output:\n{str(test_run.get('output') or '')[:3000]}"
        )

        result = UnifiedAIRouter.generate(
            prompt, context.requested_model or "auto"
        )
        return result.get("answer", "") or ""

    # ------------------------------------------------------------------
    def _repair_limit(self) -> int:
        limit = int(getattr(self, "max_repairs", DEFAULT_MAX_REPAIRS))
        try:
            from flask import current_app, has_app_context

            if has_app_context():
                limit = int(
                    current_app.config.get(
                        "CODING_AGENT_MAX_REPAIRS", limit
                    )
                )
        except Exception:  # pragma: no cover - defensive
            pass
        return max(0, min(3, limit))

    # ------------------------------------------------------------------
    # Execution context persistence (shared blackboard)
    # ------------------------------------------------------------------
    @staticmethod
    def _coding_state_key() -> str:
        return CODING_STATE_KEY

    @classmethod
    def _load_coding_state(cls, context: AgentContext) -> Dict[str, Any]:
        """Return previously stored coding state, or an empty dict."""
        state = context.shared_state or {}
        stored = state.get(cls._coding_state_key())
        return stored if isinstance(stored, dict) else {}

    @classmethod
    def _save_coding_state(
        cls,
        context: AgentContext,
        *,
        generated_files: List[str],
        test_run: Optional[Dict[str, Any]],
        repair_history: List[Dict[str, Any]],
        repair_attempts: int,
        fix_attempted: bool,
        success: bool,
    ) -> None:
        """Persist coding progress to the shared blackboard.

        Safe to call outside a Flask app context: it only mutates the in-memory
        ``shared_state`` dict and never touches the database.
        """
        if not isinstance(context.shared_state, dict):
            return
        context.shared_state[cls._coding_state_key()] = {
            "generated_files": sorted(generated_files),
            "test_run": dict(test_run or {}),
            "repair_history": list(repair_history),
            "repair_attempts": int(repair_attempts),
            "fix_attempted": bool(fix_attempted),
            "success": bool(success),
        }

    def handle(self, context: AgentContext) -> AgentResult:
        from app.agents.ai_router import UnifiedAIRouter

        prior_state = self._load_coding_state(context)
        structure = self._project_structure(context)
        prompt = self._build_prompt(context, structure)

        routed = UnifiedAIRouter.generate(
            prompt,
            context.requested_model or "auto",
            context=context.history_text() or None,
        )

        answer = str(routed.get("answer") or "")
        blocks = self._extract_code_blocks(answer)
        files = self._files_from_blocks(blocks)

        self._audit_log(
            context.user_id,
            "code",
            "code_generation",
            "success",
            {
                "provider": routed.get("provider"),
                "model": routed.get("model"),
                "files": sorted(files),
                "file_count": len(files),
            },
        )

        data: Dict[str, Any] = {
            "provider": routed.get("provider"),
            "model": routed.get("model"),
            "sources": routed.get("sources") or [],
            "project_structure": structure,
            "code_blocks": [
                {
                    "language": block["language"],
                    "chars": len(block["code"]),
                }
                for block in blocks
            ],
            "generated_files": sorted(files),
        }

        tools = ["model_router"]

        if files and self._should_run_tests(context, files):
            if self.is_cancelled(context):
                return AgentResult.failure(
                    self.name, "The request was cancelled."
                )

            # --- Approval gate: executing generated code is a write action. ---
            timeout = 30
            from flask import current_app, has_app_context

            if has_app_context():
                timeout = int(
                    current_app.config.get("CODING_AGENT_TEST_TIMEOUT", 30)
                )

            if self._code_execution_requires_approval(context):
                approval = self._request_code_execution_approval(
                    context, files, timeout
                )
                if not approval.get("approved"):
                    self._audit_log(
                        context.user_id,
                        "code",
                        "code_execution",
                        "denied",
                        {
                            "files": sorted(files),
                            "reason": approval.get("reason"),
                            "decision": approval.get("decision"),
                        },
                    )
                    data["test_run_skipped"] = (
                        "Code execution was not approved: "
                        + (approval.get("reason") or "denied")
                    )
                    return AgentResult(
                        agent=self.name,
                        success=True,
                        answer=answer
                        + "\n\n**Test execution skipped**\n"
                        + data["test_run_skipped"],
                        data=data,
                        tools_used=tools,
                    )

            max_repairs = self._repair_limit()
            repair_history = []
            test_run = {}
            fix_attempted = False

            for attempt in range(0, max_repairs + 1):
                if self.is_cancelled(context):
                    return AgentResult.failure(
                        self.name, "The request was cancelled."
                    )

                test_run = self._run_tests(files)
                data["test_run"] = test_run
                data["repair_attempts"] = attempt
                data["repair_history"] = list(repair_history)

                self._audit_log(
                    context.user_id,
                    "code",
                    "code_execution",
                    "success" if test_run.get("success") else "failure",
                    {
                        "files": sorted(files),
                        "ran": test_run.get("ran"),
                        "success": test_run.get("success"),
                        "timeout_seconds": timeout,
                        "attempt": attempt,
                        "reason": test_run.get("reason"),
                    },
                )

                if not test_run.get("ran") or test_run.get("success"):
                    break
                if attempt >= max_repairs:
                    break

                fix = self._suggest_fix(context, answer, test_run)
                fix_attempted = True
                if not fix:
                    break

                fix_files = self._files_from_blocks(
                    self._extract_code_blocks(fix)
                )
                if not fix_files:
                    break

                primary = next(
                    (
                        name
                        for name in files
                        if not name.startswith("test_")
                    ),
                    None,
                )
                applied = []
                for name, content in fix_files.items():
                    if name.startswith("test_"):
                        files[name] = content
                    elif primary:
                        files[primary] = content
                    else:
                        files[name] = content
                    applied.append(name)

                repair_history.append({
                    "attempt": attempt + 1,
                    "applied_to": applied,
                    "error_preview": str(
                        test_run.get("output") or ""
                    )[-300:],
                })
                answer += (
                    f"\n\n**Repair attempt {attempt + 1}**\n"
                    "The tests failed, so the code was corrected and re-run."
                )

            if test_run.get("ran"):
                tools.append("test_runner")

                if test_run.get("success"):
                    answer += (
                        "\n\n**Test results**\n"
                        "All generated tests passed"
                        + (
                            f" after {len(repair_history)} repair(s)."
                            if repair_history
                            else "."
                        )
                    )
                else:
                    output = str(test_run.get("output") or "")
                    answer += (
                        "\n\n**Test results** (still failing)\n"
                        + output[-MAX_TEST_OUTPUT_IN_ANSWER:]
                    )

                    if not repair_history and not fix_attempted:
                        fix = self._suggest_fix(context, answer, test_run)
                        if fix:
                            data["fix_suggestion"] = fix
                            answer += "\n\n**Suggested fix**\n" + fix
            elif test_run.get("reason"):
                data["test_run_skipped"] = test_run["reason"]

        if files:
            self._save_coding_state(
                context,
                generated_files=sorted(files),
                test_run=data.get("test_run", {}),
                repair_history=data.get("repair_history", []),
                repair_attempts=data.get("repair_attempts", 0),
                fix_attempted=bool(data.get("fix_suggestion")),
                success=bool((data.get("test_run") or {}).get("success")),
            )

        return AgentResult(
            agent=self.name,
            success=True,
            answer=answer,
            data=data,
            tools_used=tools,
        )
