"""Safe mathematical expression evaluator.

Uses Python's :mod:`ast` module to evaluate a restricted subset of
arithmetic expressions. :func:`eval` is never used, so callers cannot
inject arbitrary Python code.
"""

import ast
import operator

OPERATORS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.Pow: operator.pow,
    ast.Mod: operator.mod,
    ast.USub: operator.neg,
    ast.UAdd: operator.pos,
}

# Guard against runaway values from e.g. 10 ** 1000.
_MAX_ABS_VALUE = 1e12


def _calculate_node(node):
    if isinstance(node, ast.Constant):
        if isinstance(node.value, bool) or not isinstance(
            node.value, (int, float)
        ):
            raise ValueError("Only numeric values are allowed.")
        if abs(node.value) > _MAX_ABS_VALUE:
            raise ValueError("Number is too large.")
        return node.value

    if isinstance(node, ast.BinOp):
        operation = OPERATORS.get(type(node.op))
        if operation is None:
            raise ValueError("Unsupported mathematical operator.")
        left = _calculate_node(node.left)
        right = _calculate_node(node.right)
        result = operation(left, right)
        if abs(result) > _MAX_ABS_VALUE:
            raise ValueError("Result is too large.")
        return result

    if isinstance(node, ast.UnaryOp):
        operation = OPERATORS.get(type(node.op))
        if operation is None:
            raise ValueError("Unsupported unary operator.")
        operand = _calculate_node(node.operand)
        return operation(operand)

    raise ValueError("Unsupported expression element.")


def calculate(expression):
    """Safely evaluate a mathematical expression.

    Returns a dict with ``success``, ``expression`` and ``result`` keys.
    Raises :class:`ValueError` for unsafe or unsupported input.
    """
    if not isinstance(expression, str) or not expression.strip():
        raise ValueError("A mathematical expression is required.")

    tree = ast.parse(expression.strip(), mode="eval")
    result = _calculate_node(tree.body)

    # Normalise whole-number floats back to int for cleaner output.
    if isinstance(result, float) and result.is_integer():
        result = int(result)

    return {
        "success": True,
        "expression": expression.strip(),
        "result": result,
    }
