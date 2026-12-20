"""Central allowlist of executable AI tools.

Only tools registered here may be executed by the assistant. The registry
maps a tool name to its description, permission requirements, confirmation
flag, JSON Schema input schema and handler function.

The registry is the security authority: Ollama or Gemini may suggest a tool
call, but neither may execute arbitrary code or bypass backend validation.
Every suggested call is looked up here and validated before execution.
"""

from app.tools.calculator_tool import calculate
from app.tools.datetime_tool import get_current_time
from app.tools.file_read_tool import read_file
from app.tools.calculation_tool import calculate_safe, execute_safe_code, run_code_tests

TOOLS = {
    "calculator": {
        "description": "Perform basic mathematical calculations.",
        "permission": "read",
        "requires_confirmation": False,
        "handler": calculate,
        "input_schema": {
            "type": "object",
            "properties": {
                "expression": {
                    "type": "string",
                    "description": (
                        "A safe arithmetic expression using numbers and "
                        "+ - * / % ** and parentheses, e.g. '0.15 * 2500'."
                    ),
                }
            },
            "required": ["expression"],
            "additionalProperties": False,
        },
    },
    "current_time": {
        "description": "Get the current UTC date and time.",
        "permission": "read",
        "requires_confirmation": False,
        "handler": get_current_time,
        "input_schema": {
            "type": "object",
            "properties": {},
            "required": [],
            "additionalProperties": False,
        },
    },
    "file_read": {
        "description": "Read contents of a document or file.",
        "permission": "read",
        "requires_confirmation": False,
        "handler": read_file,
        "input_schema": {
            "type": "object",
            "properties": {
                "file_path": {
                    "type": "string",
                    "description": "Path to the file relative to uploads directory",
                }
            },
            "required": ["file_path"],
            "additionalProperties": False,
        },
    },
    "calculation": {
        "description": "Execute safe Python code for data analysis.",
        "permission": "write",
        "requires_confirmation": True,
        "handler": calculate_safe,
        "input_schema": {
            "type": "object",
            "properties": {
                "code": {
                    "type": "string",
                    "description": "Python code to execute (sandboxed)",
                },
                "timeout": {
                    "type": "integer",
                    "description": "Timeout in seconds",
                    "default": 30,
                }
            },
            "required": ["code"],
            "additionalProperties": False,
        },
    },
    "code_execution": {
        "description": "Run generated Python tests in an isolated temporary environment.",
        "permission": "write",
        "requires_confirmation": True,
        "handler": run_code_tests,
        "input_schema": {
            "type": "object",
            "properties": {
                "files": {
                    "type": "object",
                    "description": (
                        "Mapping of filename to Python source code. "
                        "Include at least one file starting with 'test_'."
                    ),
                    "additionalProperties": {"type": "string"},
                },
                "timeout_seconds": {
                    "type": "integer",
                    "description": "Timeout in seconds for the test run.",
                    "default": 30,
                },
            },
            "required": ["files"],
            "additionalProperties": False,
        },
    },
}


def list_tools():
    """Return a JSON-safe list of registered tools (handlers excluded)."""
    return [
        {
            "name": name,
            "description": tool["description"],
            "permission": tool["permission"],
            "requires_confirmation": tool["requires_confirmation"],
            "input_schema": tool["input_schema"],
        }
        for name, tool in TOOLS.items()
    ]


def get_tool(name):
    """Return the registered tool definition for ``name`` or ``None``."""
    return TOOLS.get(name)


def execute_tool(tool_name, arguments):
    """Look up and invoke a registered tool by name.

    Raises :class:`KeyError` for unknown tools and propagates handler errors
    so the caller can record a failed execution.
    """
    if not isinstance(tool_name, str) or not tool_name.strip():
        raise ValueError("A tool name is required.")

    tool = TOOLS.get(tool_name)
    if tool is None:
        raise KeyError(f"Unknown tool: {tool_name}")

    if not isinstance(arguments, dict):
        raise ValueError("Tool arguments must be an object.")

    handler = tool["handler"]
    return handler(**arguments)
