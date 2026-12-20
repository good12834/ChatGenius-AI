"""Isolated Python test execution for the coding agent.

Each run gets a fresh temporary directory, a sanitized environment (no API
keys, database URLs or provider credentials), bounded input files, a hard
timeout and truncated output. The temporary directory is always removed.

This is *process isolation*, not a security sandbox: the child runs as the
same OS user. It is meant for locally generated Python tests, not for
untrusted code.
"""

from __future__ import annotations

import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Dict, Optional

try:
    import resource  # Unix-only process resource limits; unavailable on Windows.
    _HAS_RESOURCE = True
except Exception:  # pragma: no cover - Windows / restricted builds
    resource = None  # type: ignore[assignment]
    _HAS_RESOURCE = False

logger = logging.getLogger(__name__)

MAX_FILES = 10
MAX_TOTAL_BYTES = 50000
MAX_OUTPUT_CHARS = 8000
DEFAULT_TIMEOUT_SECONDS = 30

# Process-level guardrails for the isolated test child. These are best-effort:
# ``resource`` limits are enforced inside the child before exec, but the child
# still runs as the same OS user, so this is process isolation, not a security
# sandbox. Full container isolation is provided by Phase 10.2 (Docker).
DEFAULT_CPU_SECONDS = 30
DEFAULT_MEMORY_BYTES = 256 * 1024 * 1024  # 256 MiB address-space cap
DEFAULT_MAX_OPEN_FILES = 16
DEFAULT_MAX_CHILD_PROCESSES = 4
MAX_CHILD_FILE_SIZE_BYTES = 10 * 1024 * 1024  # 10 MiB the child may write

_SENSITIVE_ENV = re.compile(
    r"(API_KEY|APIKEY|SECRET|TOKEN|PASSWORD|PASSWD|CREDENTIAL"
    r"|DATABASE_URL|JWT|GEMINI|OLLAMA|MYSQL|AWS_|AZURE_"
    r"|OPENAI|ANTHROPIC|GOOGLE_)",
    re.IGNORECASE,
)
_SAFE_FILE_NAME = re.compile(r"^[A-Za-z0-9_\-]+\.py$")


def _apply_resource_limits(
    cpu_seconds: int,
    memory_bytes: int,
    max_open_files: int,
    max_child_processes: int,
):
    """Return a ``preexec_fn`` that caps child-process resources (Unix only)."""

    def apply_limits() -> None:
        if not _HAS_RESOURCE:
            return
        limits = [
            (getattr(resource, "RLIMIT_CPU", None), (cpu_seconds, cpu_seconds)),
            (getattr(resource, "RLIMIT_AS", None), (memory_bytes, memory_bytes)),
            (
                getattr(resource, "RLIMIT_FSIZE", None),
                (MAX_CHILD_FILE_SIZE_BYTES, MAX_CHILD_FILE_SIZE_BYTES),
            ),
            (
                getattr(resource, "RLIMIT_NOFILE", None),
                (max_open_files, max_open_files),
            ),
            (
                getattr(resource, "RLIMIT_NPROC", None),
                (max_child_processes, max_child_processes),
            ),
        ]
        for limit_resource, values in limits:
            if limit_resource is None:
                continue
            try:
                resource.setrlimit(limit_resource, values)
            except Exception:  # pragma: no cover - platform-dependent limits
                pass

    return apply_limits


class CodeExecutionError(RuntimeError):
    """The files could not be accepted for execution."""


def _decode(value) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return str(value)


class CodeExecutionService:
    """Runs pytest on generated Python files in an isolated directory."""

    @staticmethod
    def sanitized_env() -> Dict[str, str]:
        env = {
            key: value
            for key, value in os.environ.items()
            if not _SENSITIVE_ENV.search(key)
        }
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "1"
        env.pop("PYTHONPATH", None)
        return env

    @staticmethod
    def validate_files(files: Dict[str, str]) -> None:
        if not isinstance(files, dict) or not files:
            raise CodeExecutionError("No files to run.")

        if len(files) > MAX_FILES:
            raise CodeExecutionError("Too many files to run.")

        total = 0
        for name, content in files.items():
            if not isinstance(name, str) or not _SAFE_FILE_NAME.match(name):
                raise CodeExecutionError(
                    f"Unsafe file name: {name!r}"
                )
            if not isinstance(content, str):
                raise CodeExecutionError(
                    f"File {name} must contain text."
                )
            total += len(content.encode("utf-8"))

        if total > MAX_TOTAL_BYTES:
            raise CodeExecutionError("Generated files are too large.")

    @staticmethod
    def run_python_tests(
        files: Dict[str, str],
        *,
        timeout_seconds: Optional[int] = None,
        test_file: Optional[str] = None,
        cpu_seconds: Optional[int] = None,
        memory_bytes: Optional[int] = None,
        max_open_files: Optional[int] = None,
        max_child_processes: Optional[int] = None,
    ) -> Dict[str, object]:
        CodeExecutionService.validate_files(files)

        cpu_limit = int(cpu_seconds or DEFAULT_CPU_SECONDS)
        memory_limit = int(memory_bytes or DEFAULT_MEMORY_BYTES)
        open_files_limit = int(max_open_files or DEFAULT_MAX_OPEN_FILES)
        child_processes_limit = int(max_child_processes or DEFAULT_MAX_CHILD_PROCESSES)

        target = test_file or next(
            (name for name in files if name.startswith("test_")), None
        )
        if target is None:
            return {
                "ran": False,
                "success": False,
                "reason": "No test file was provided.",
            }

        timeout = max(
            1,
            int(timeout_seconds or DEFAULT_TIMEOUT_SECONDS),
        )

        work_dir = tempfile.mkdtemp(prefix="cg_agent_tests_")

        try:
            for name, content in files.items():
                (Path(work_dir) / name).write_text(
                    content, encoding="utf-8"
                )

            command = [
                sys.executable,
                "-m",
                "pytest",
                "-q",
                "-p",
                "no:cacheprovider",
                target,
            ]

            started = time.perf_counter()
            timed_out = False
            stdout = ""
            stderr = ""
            return_code = None

            preexec_fn = None
            if _HAS_RESOURCE and os.name != "nt":
                preexec_fn = _apply_resource_limits(
                    cpu_limit,
                    memory_limit,
                    open_files_limit,
                    child_processes_limit,
                )
            try:
                completed = subprocess.run(
                    command,
                    cwd=work_dir,
                    env=CodeExecutionService.sanitized_env(),
                    capture_output=True,
                    text=True,
                    timeout=timeout,
                    stdin=subprocess.DEVNULL,
                    preexec_fn=preexec_fn,
                )
                return_code = completed.returncode
                stdout = _decode(completed.stdout)
                stderr = _decode(completed.stderr)
            except subprocess.TimeoutExpired as error:
                timed_out = True
                stdout = _decode(error.stdout)
                stderr = _decode(error.stderr)
            except Exception as error:
                logger.warning(
                    "Test execution failed (%s)", type(error).__name__
                )
                return {
                    "ran": False,
                    "success": False,
                    "reason": "The test environment could not start.",
                    "duration_ms": int(
                        (time.perf_counter() - started) * 1000
                    ),
                }

            duration_ms = int((time.perf_counter() - started) * 1000)
            output = (stdout + stderr)[:MAX_OUTPUT_CHARS]

            return {
                "ran": True,
                "success": (return_code == 0) and not timed_out,
                "timed_out": timed_out,
                "exit_code": return_code,
                "duration_ms": duration_ms,
                "test_file": target,
                "timeout_seconds": timeout,
                "cpu_seconds": cpu_limit,
                "memory_bytes": memory_limit,
                "output": output,
            }
        finally:
            shutil.rmtree(work_dir, ignore_errors=True)
