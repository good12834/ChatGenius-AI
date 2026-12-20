"""Structured multi-file patch engine.

Patches are validated against the repository's modification boundaries,
checked for conflicts, diffed, applied in a temporary workspace for testing,
and only written to the real project after explicit approval. Application keeps
backups so a failure (or a later decision) can roll back.

The React review/approval interface is a later milestone.
"""

from __future__ import annotations

import difflib
import hashlib
import logging
import os
import py_compile
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional

from app.services.repository_service import (
    ALLOWED_EXTENSIONS,
    RepositoryError,
    RepositoryService,
)

logger = logging.getLogger(__name__)

MAX_PATCHES = 20
MAX_CONTENT_CHARS = 200_000
MAX_WORKSPACE_BYTES = 50 * 1024 * 1024
DEFAULT_CHECK_TIMEOUT = 60


class PatchError(ValueError):
    """A patch set is invalid or cannot be applied."""


def _sha256(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(65536), b""):
            digest.update(block)
    return digest.hexdigest()


@dataclass
class FilePatch:
    path: str
    operation: str = "update"  # create | update | delete
    content: Optional[str] = None
    expected_sha256: Optional[str] = None

    @classmethod
    def from_dict(cls, data: Any) -> "FilePatch":
        if not isinstance(data, dict):
            raise PatchError("Each patch must be an object.")

        path = data.get("path")
        operation = str(data.get("operation") or "update").lower()
        content = data.get("content")
        expected = data.get("expected_sha256")

        if not isinstance(path, str) or not path.strip():
            raise PatchError("Each patch needs a path.")
        if operation not in ("create", "update", "delete"):
            raise PatchError(f"Invalid patch operation: {operation}")
        if operation in ("create", "update") and not isinstance(
            content, str
        ):
            raise PatchError(f"{path}: content is required.")
        if expected is not None and not isinstance(expected, str):
            raise PatchError(f"{path}: invalid expected_sha256.")

        return cls(
            path=path.strip().replace("\\", "/"),
            operation=operation,
            content=content,
            expected_sha256=expected,
        )

    def to_dict(self) -> Dict[str, Any]:
        return {
            "path": self.path,
            "operation": self.operation,
            "content_chars": len(self.content or ""),
            "expected_sha256": self.expected_sha256,
        }


@dataclass
class PatchValidation:
    patches: List[FilePatch] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)

    @property
    def is_valid(self) -> bool:
        return not self.errors

    def to_dict(self) -> Dict[str, Any]:
        return {
            "valid": self.is_valid,
            "errors": list(self.errors),
            "warnings": list(self.warnings),
            "patches": [patch.to_dict() for patch in self.patches],
        }


class PatchEngine:
    def __init__(self, root: str):
        self.repository = RepositoryService(root)
        self.root = self.repository.root

    # ------------------------------------------------------------------
    # Validation and conflict detection
    # ------------------------------------------------------------------
    def validate(self, patches: Iterable[Any]) -> PatchValidation:
        result = PatchValidation()

        raw_patches = list(patches or [])
        if not raw_patches:
            result.errors.append("At least one patch is required.")
            return result
        if len(raw_patches) > MAX_PATCHES:
            result.errors.append(
                f"At most {MAX_PATCHES} patches are allowed per set."
            )
            return result

        seen = set()

        for raw in raw_patches:
            if isinstance(raw, FilePatch):
                patch = raw
            else:
                try:
                    patch = FilePatch.from_dict(raw)
                except PatchError as error:
                    result.errors.append(str(error))
                    continue

            result.patches.append(patch)

            if patch.path in seen:
                result.errors.append(
                    f"{patch.path}: conflicting patches for the same file."
                )
                continue
            seen.add(patch.path)

            try:
                absolute = self.repository.resolve(patch.path)
            except RepositoryError as error:
                result.errors.append(f"{patch.path}: {error}")
                continue

            if self.repository.is_protected(patch.path):
                result.errors.append(
                    f"{patch.path}: protected file cannot be modified."
                )

            extension = os.path.splitext(patch.path)[1].lower()
            if extension not in ALLOWED_EXTENSIONS:
                result.errors.append(
                    f"{patch.path}: this file type cannot be modified."
                )

            exists = os.path.isfile(absolute)

            if patch.operation == "create" and exists:
                result.errors.append(f"{patch.path}: file already exists.")
            if patch.operation in ("update", "delete") and not exists:
                result.errors.append(f"{patch.path}: file does not exist.")

            if (
                patch.content is not None
                and len(patch.content) > MAX_CONTENT_CHARS
            ):
                result.errors.append(f"{patch.path}: content is too large.")

            if patch.expected_sha256 and exists:
                if _sha256(absolute) != patch.expected_sha256:
                    result.errors.append(
                        f"{patch.path}: the file changed since the patch "
                        "was generated (hash mismatch)."
                    )
            elif patch.expected_sha256 and patch.operation != "create":
                result.warnings.append(
                    f"{patch.path}: expected hash ignored for a missing file."
                )

        return result

    # ------------------------------------------------------------------
    # Diffs
    # ------------------------------------------------------------------
    def diff(self, patch: FilePatch) -> str:
        absolute = self.repository.resolve(patch.path)
        before = ""
        if os.path.isfile(absolute):
            with open(
                absolute, "r", encoding="utf-8", errors="replace"
            ) as handle:
                before = handle.read(MAX_CONTENT_CHARS)

        after = "" if patch.operation == "delete" else (patch.content or "")

        return "".join(
            difflib.unified_diff(
                before.splitlines(keepends=True),
                after.splitlines(keepends=True),
                fromfile=f"a/{patch.path}",
                tofile=f"b/{patch.path}",
            )
        )

    def diff_set(self, patches: Iterable[FilePatch]) -> str:
        return "\n".join(self.diff(patch) for patch in patches).strip()

    # ------------------------------------------------------------------
    # Temporary workspace
    # ------------------------------------------------------------------
    def apply_to_workspace(
        self,
        patches: Iterable[FilePatch],
        *,
        workspace: Optional[str] = None,
    ) -> Dict[str, Any]:
        validation = self.validate(patches)
        if not validation.is_valid:
            raise PatchError("; ".join(validation.errors))

        workspace = workspace or tempfile.mkdtemp(prefix="cg_patch_ws_")
        repository_files = self.repository.index()

        copied = 0
        total = 0
        for relative, item in repository_files.items():
            if total + item.size_bytes > MAX_WORKSPACE_BYTES:
                break
            target = os.path.join(
                workspace, relative.replace("/", os.sep)
            )
            os.makedirs(os.path.dirname(target), exist_ok=True)
            shutil.copy2(item.absolute_path, target)
            copied += 1
            total += item.size_bytes

        applied = []
        for patch in validation.patches:
            target = os.path.join(
                workspace, patch.path.replace("/", os.sep)
            )
            resolved = os.path.realpath(target)
            if os.path.commonpath([os.path.realpath(workspace), resolved]) != os.path.realpath(workspace):
                raise PatchError(f"{patch.path}: escapes the workspace.")

            if patch.operation == "delete":
                if os.path.isfile(resolved):
                    os.remove(resolved)
            else:
                os.makedirs(os.path.dirname(resolved), exist_ok=True)
                with open(resolved, "w", encoding="utf-8") as handle:
                    handle.write(patch.content or "")
            applied.append(patch.path)

        return {
            "workspace": workspace,
            "copied_files": copied,
            "applied": applied,
        }

    # ------------------------------------------------------------------
    # Checks in the workspace
    # ------------------------------------------------------------------
    def run_checks(
        self, workspace: str, *, timeout: int = DEFAULT_CHECK_TIMEOUT
    ) -> Dict[str, Any]:
        from app.services.code_execution_service import CodeExecutionService

        python_files = []
        for current, _dirs, files in os.walk(workspace):
            for name in files:
                if name.endswith(".py"):
                    python_files.append(os.path.join(current, name))

        compile_failures = []
        for path in python_files:
            try:
                py_compile.compile(path, doraise=True)
            except py_compile.PyCompileError as error:
                compile_failures.append({
                    "file": os.path.relpath(path, workspace).replace(
                        "\\", "/"
                    ),
                    "error": str(error.msg)[:500],
                })

        test_files = [
            os.path.relpath(path, workspace).replace("\\", "/")
            for path in python_files
            if os.path.basename(path).startswith("test_")
        ]

        tests = None
        if test_files:
            env = CodeExecutionService.sanitized_env()
            try:
                completed = subprocess.run(
                    [sys.executable, "-m", "pytest", "-q", *test_files],
                    cwd=workspace,
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=max(5, int(timeout)),
                    stdin=subprocess.DEVNULL,
                )
                tests = {
                    "ran": True,
                    "success": completed.returncode == 0,
                    "exit_code": completed.returncode,
                    "output": (
                        (completed.stdout or "") + (completed.stderr or "")
                    )[:8000],
                    "test_files": test_files,
                }
            except subprocess.TimeoutExpired:
                tests = {
                    "ran": True,
                    "success": False,
                    "timed_out": True,
                    "output": "The workspace tests timed out.",
                    "test_files": test_files,
                }

        return {
            "success": not compile_failures
            and (tests is None or bool(tests.get("success"))),
            "python_files": len(python_files),
            "compile_failures": compile_failures,
            "tests": tests,
        }

    # ------------------------------------------------------------------
    # Approved application and rollback
    # ------------------------------------------------------------------
    def apply(
        self,
        patches: Iterable[FilePatch],
        *,
        approved: bool = False,
    ) -> Dict[str, Any]:
        if approved is not True:
            raise PatchError(
                "Applying patches requires explicit approval."
            )

        validation = self.validate(patches)
        if not validation.is_valid:
            raise PatchError("; ".join(validation.errors))

        backup_dir = tempfile.mkdtemp(prefix="cg_patch_backup_")
        applied: List[str] = []

        try:
            for patch in validation.patches:
                target = self.repository.resolve(patch.path)
                backup = os.path.join(
                    backup_dir, patch.path.replace("/", os.sep)
                )

                if os.path.isfile(target):
                    os.makedirs(os.path.dirname(backup), exist_ok=True)
                    shutil.copy2(target, backup)

                if patch.operation == "delete":
                    if os.path.isfile(target):
                        os.remove(target)
                else:
                    os.makedirs(os.path.dirname(target), exist_ok=True)
                    with open(target, "w", encoding="utf-8") as handle:
                        handle.write(patch.content or "")

                applied.append(patch.path)
        except Exception:
            logger.exception("Patch application failed; rolling back")
            self.rollback({
                "backup_dir": backup_dir,
                "applied": applied,
            })
            shutil.rmtree(backup_dir, ignore_errors=True)
            raise

        return {
            "applied": applied,
            "backup_dir": backup_dir,
            "diff": self.diff_set(validation.patches),
        }

    def rollback(self, application: Dict[str, Any]) -> int:
        """Restore backed-up files and remove files created by the patch."""
        backup_dir = (application or {}).get("backup_dir")
        applied = (application or {}).get("applied") or []
        if not backup_dir or not applied:
            return 0

        restored = 0
        for relative in applied:
            backup = os.path.join(
                backup_dir, relative.replace("/", os.sep)
            )
            target = self.repository.resolve(relative)

            if os.path.isfile(backup):
                shutil.copy2(backup, target)
                restored += 1
            elif os.path.isfile(target):
                os.remove(target)
                restored += 1

        return restored
