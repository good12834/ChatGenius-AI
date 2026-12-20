"""Safe calculation tool stub.

Provides ``calculate_safe`` and ``execute_safe_code`` referenced by the tool
registry. The full sandboxed code execution implementation can be added here
later; for now the functions delegate to the safe arithmetic calculator so the
registry imports cleanly and tools remain functional.
"""

from app.tools.calculator_tool import calculate as _calculate


def calculate_safe(code, timeout=30):
    """Evaluate a mathematical expression safely.

    Accepts a code string (treated as an arithmetic expression) and an
    optional timeout (kept for interface compatibility). Returns a dict with
    ``success`` and ``result`` keys.
    """
    if not isinstance(code, str) or not code.strip():
        raise ValueError("A calculation expression is required.")
    return _calculate(code)


def execute_safe_code(code, timeout=30):
    """Alias for :func:`calculate_safe` kept for interface compatibility."""
    return calculate_safe(code, timeout=timeout)


def run_code_tests(files, timeout_seconds=None, **_kwargs):
    """Run generated Python tests in an isolated temporary environment.

    This is a confirmation-gated tool: the model may suggest it, but a human
    must approve before the code executes. Delegates to
    :class:`app.services.code_execution_service.CodeExecutionService`, which
    applies process-level resource limits (CPU, memory, file descriptors,
    child processes) and always removes its temporary directory.

    Returns a dict with ``ran``, ``success``, ``output`` and related keys.
    """
    from app.services.code_execution_service import CodeExecutionService

    return CodeExecutionService.run_python_tests(
        files,
        timeout_seconds=timeout_seconds,
    )
