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
