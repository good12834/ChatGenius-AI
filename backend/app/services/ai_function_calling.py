"""AI function calling for the unified chat assistant.

Ollama and Gemini are asked (via a tool-aware system prompt) to decide when
an available tool is useful and to generate structured tool arguments. This
service parses those suggestions, validates them against the backend tool
registry (the security authority), executes them, and feeds the results back
to the model so it can compose a final answer.

Multiple tool calls are supported in one turn (multi-tool workflows), with a
hard iteration cap to prevent runaway loops. Tools flagged
``requires_confirmation`` are not executed automatically: the caller receives
a ``confirmation_required`` event and must approve the call before it runs.
"""

from __future__ import annotations

import json
import logging
import re
from typing import Callable, Optional

from app.services.tool_execution_service import ToolExecutionService
from app.tools.tool_registry import get_tool, list_tools

logger = logging.getLogger(__name__)

# Marker the model uses to request a tool call. Kept simple so small local
# models (e.g. Ollama Gemma) can emit it reliably.
_TOOL_CALL_RE = re.compile(
    r"<TOOL_CALL>\s*(\{.*?\})\s*</TOOL_CALL>", re.DOTALL | re.IGNORECASE
)

# Hard cap on tool-call iterations per turn so a misbehaving model cannot
# trigger an unbounded sequence of tool executions.
MAX_TOOL_STEPS = 5


class FunctionCallingError(RuntimeError):
    """Raised when the AI function calling loop cannot produce an answer."""

def build_tool_system_prompt() -> str:
    """Return a system prompt that teaches the model to use registered tools."""
    tools_payload = json.dumps(list_tools(), indent=2)
    return (
        "You are ChatGenius AI, a helpful assistant with access to tools. "
        "Use a tool only when it is genuinely useful for the user's request. "
        "Available tools (JSON):\n"
        f"{tools_payload}\n\n"
        "Rules:\n"
        "1. If a tool can answer the request, emit exactly one tool call "
        "using this format and nothing else:\n"
        '   <TOOL_CALL>\n'
        '   {"name": "tool_name", "arguments": { ... }}\n'
        "   </TOOL_CALL>\n"
        "2. Fill ``arguments`` with values matching each tool's input schema. "
        "For the calculator, convert the user's words into a safe arithmetic "
        "expression (e.g. \"15% of 2,500\" becomes \"0.15 * 2500\").\n"
        "3. Never invent tools or arguments not present in the schema.\n"
        "4. After a tool result is returned, continue: run another tool if "
        "needed, or give your final answer in plain text.\n"
        "5. If no tool applies, answer directly in plain text without any "
        "<TOOL_CALL> block.\n"
        "6. Never ask the user for confirmation; the backend handles that.\n"
    )

def parse_tool_call(text: str) -> Optional[dict]:
    """Extract a single tool-call request from model output."""
    if not isinstance(text, str):
        return None
    match = _TOOL_CALL_RE.search(text)
    if not match:
        return None
    payload = match.group(1).strip()
    try:
        data = json.loads(payload)
    except json.JSONDecodeError as exc:
        raise FunctionCallingError(
            "The model produced a malformed tool call."
        ) from exc
    if not isinstance(data, dict) or "name" not in data:
        raise FunctionCallingError("The model produced an invalid tool call.")
    arguments = data.get("arguments", {})
    if not isinstance(arguments, dict):
        arguments = {}
    return {"name": data["name"], "arguments": arguments}


def validate_tool_call(tool_call: dict) -> None:
    """Validate a suggested tool call against the backend registry.

    The registry is the security authority: unknown tools and malformed
    arguments are rejected here before anything is executed.
    """
    name = tool_call.get("name")
    if not isinstance(name, str) or not name.strip():
        raise FunctionCallingError("Tool name is required.")
    tool = get_tool(name)
    if tool is None:
        raise FunctionCallingError(f"Unknown tool: {name}")
    arguments = tool_call.get("arguments", {})
    if not isinstance(arguments, dict):
        raise FunctionCallingError("Tool arguments must be an object.")
    schema = tool.get("input_schema", {})
    _validate_arguments_against_schema(arguments, schema, tool.get("description", name))


def _validate_arguments_against_schema(
    arguments: dict, schema: dict, tool_label: str
) -> None:
    """Best-effort validation of arguments against a JSON Schema subset."""
    if not isinstance(schema, dict):
        return
    expected_type = schema.get("type")
    if expected_type and expected_type != "object":
        return
    required = schema.get("required", []) or []
    properties = schema.get("properties", {}) or {}
    for key in required:
        if key not in arguments:
            raise FunctionCallingError(
                f"Tool {tool_label} requires argument '{key}'."
            )
    additional_allowed = schema.get("additionalProperties", True)
    if not additional_allowed:
        for key in arguments:
            if key not in properties:
                raise FunctionCallingError(
                    f"Tool {tool_label} does not accept argument '{key}'."
                )
    for key, value in arguments.items():
        prop_schema = properties.get(key)
        if not isinstance(prop_schema, dict):
            continue
        prop_type = prop_schema.get("type")
        if prop_type == "string" and not isinstance(value, str):
            raise FunctionCallingError(
                f"Tool {tool_label} argument '{key}' must be a string."
            )
        if prop_type == "integer" and not isinstance(value, int):
            raise FunctionCallingError(
                f"Tool {tool_label} argument '{key}' must be an integer."
            )
        if prop_type == "number" and not isinstance(value, (int, float)):
            raise FunctionCallingError(
                f"Tool {tool_label} argument '{key}' must be a number."
            )
        if prop_type == "boolean" and not isinstance(value, bool):
            raise FunctionCallingError(
                f"Tool {tool_label} argument '{key}' must be a boolean."
            )


class AIFunctionCaller:
    """Orchestrates a tool-using conversation turn with the AI provider."""

    def __init__(
        self,
        generate_fn: Callable[[list, str], dict],
        stream_fn: Callable[[list, str], object],
        *,
        max_steps: int = MAX_TOOL_STEPS,
    ):
        """Create a function caller.

        ``generate_fn(messages, model)`` returns a non-streaming response
        dict with a ``content`` key (used to decide on tool calls).
        ``stream_fn(messages, model)`` yields text chunks (used to stream
        the final answer once no more tools are needed).
        """
        self.generate_fn = generate_fn
        self.stream_fn = stream_fn
        self.max_steps = max_steps
        self._tool_execution_history = []  # Track tool executions for multi-tool workflows

    def run(
        self,
        *,
        messages: list,
        model: str,
        user_id: int,
        conversation_id: Optional[int],
        emit: Callable[[str, dict], None],
        on_confirm: Optional[Callable[[dict], object]] = None,
    ) -> dict:
        """Run the AI function calling loop.

        Calls ``emit(event_name, payload)`` for every SSE event the client
        should receive (``tool_start``, ``tool_result``, ``tool_error``,
        ``token``, ``done``).

        Returns a dict describing the outcome for the caller to persist.
        """
        tool_calls = []
        current_messages = list(messages)

        for step in range(self.max_steps + 1):
            is_final_step = step == self.max_steps
            try:
                response = self.generate_fn(current_messages, model)
            except Exception as exc:
                logger.exception("AI generation failed during function calling")
                emit(
                    "error",
                    {
                        "success": False,
                        "message": (
                            "The AI provider could not answer during tool use. "
                            "Check that Ollama is running."
                        ),
                    },
                )
                return {"success": False, "tool_calls": tool_calls}

            content = response.get("content") or ""
            tool_call = None

            if not is_final_step:
                try:
                    tool_call = parse_tool_call(content)
                except FunctionCallingError as exc:
                    emit("tool_error", {"success": False, "message": str(exc)})
                    tool_call = None
                    content = (
                        "I had trouble using a tool for that request, but "
                        "here is the best answer I can give."
                    )

            if tool_call is None:
                full_chunks = []
                answer_text = content.strip() or content
                try:
                    for chunk in self.stream_fn(current_messages, model):
                        if chunk:
                            full_chunks.append(chunk)
                            emit("token", {"content": chunk})
                except Exception:
                    logger.exception("AI streaming failed during function calling")
                    emit(
                        "error",
                        {
                            "success": False,
                            "message": (
                                "The AI provider could not finish the answer. "
                                "Check that Ollama is running."
                            ),
                        },
                    )
                    return {"success": False, "tool_calls": tool_calls}

                answer = "".join(full_chunks).strip() or answer_text
                return {
                    "success": True,
                    "answer": answer,
                    "tool_calls": tool_calls,
                    "provider": response.get("provider", "ollama"),
                    "model": response.get("model", model),
                }

            # A tool call was requested. Validate via the registry (security
            # authority) before anything runs.
            try:
                validate_tool_call(tool_call)
            except FunctionCallingError as exc:
                emit("tool_error", {"success": False, "message": str(exc)})
                current_messages.append({"role": "assistant", "content": content})
                current_messages.append(
                    {
                        "role": "user",
                        "content": (
                            f"The tool call you requested was rejected: "
                            f"{exc}. Please either call a different available "
                            f"tool or answer the user directly without tools."
                        ),
                    }
                )
                continue

            tool_name = tool_call["name"]
            arguments = tool_call["arguments"]
            tool_def = get_tool(tool_name)

            # Confirmation gate for write actions. A tool that requires
            # approval is NEVER executed without an explicit approval
            # callback returning True.
            if tool_def.get("requires_confirmation"):
                emit(
                    "confirmation_required",
                    {
                        "success": False,
                        "tool_name": tool_name,
                        "arguments": arguments,
                        "message": (
                            f"Approval required before running {tool_name}."
                        ),
                    },
                )
                approval = (
                    on_confirm(tool_call) if on_confirm is not None else False
                )
                if approval is not True:
                    emit(
                        "tool_error",
                        {
                            "success": False,
                            "tool_name": tool_name,
                            "message": (
                                "Tool execution requires approval and was "
                                "not run."
                            ),
                        },
                    )
                    current_messages.append({"role": "assistant", "content": content})
                    current_messages.append(
                        {
                            "role": "user",
                            "content": (
                                f"The tool {tool_name} was not approved and "
                                f"was not run. Answer the user directly "
                                f"without that tool."
                            ),
                        }
                    )
                    continue

            # Emit the running state so the UI can show tool activity.
            emit(
                "tool_start",
                {
                    "tool_name": tool_name,
                    "arguments": arguments,
                    "status": "running",
                },
            )

            # Execute via the service layer: validation + audit log.
            execution = ToolExecutionService.execute(
                user_id=user_id,
                tool_name=tool_name,
                arguments=arguments,
                conversation_id=conversation_id,
            )

            execution_status = (
                "success" if execution.get("success") else "failed"
            )
            call_record = {
                "name": tool_name,
                "arguments": arguments,
                "execution_id": execution.get("execution_id"),
                "status": execution_status,
            }
            if execution.get("success"):
                call_record["result_summary"] = self._summarize_result(
                    execution
                )
            elif execution.get("error"):
                call_record["error"] = execution.get("error")

            tool_calls.append(call_record)

            # Track execution in per-call history for multi-tool workflow awareness
            self._tool_execution_history.append(
                {
                    "name": tool_name,
                    "arguments": arguments,
                    "execution_id": execution.get("execution_id"),
                    "status": execution_status,
                    "result": execution.get("result"),
                    "error": execution.get("error"),
                }
            )

            emit(
                "tool_result",
                {
                    "tool_name": tool_name,
                    "arguments": arguments,
                    "execution": execution,
                    "status": execution_status,
                },
            )

            # Feed the outcome back to the model so it can continue the
            # workflow (another tool) or compose the final answer.
            outcome_summary = self._summarize_result(execution)
            current_messages.append({"role": "assistant", "content": content})
            current_messages.append(
                {
                    "role": "user",
                    "content": (
                        f"Tool result for {tool_name}: {outcome_summary}\n"
                        "Continue with another tool if needed, or give your "
                        "final answer now."
                    ),
                }
            )

        # Iteration cap reached without a final answer.
        emit(
            "error",
            {
                "success": False,
                "message": (
                    "Tool use reached its step limit. I'll answer with what "
                    "I have so far."
                ),
            },
        )
        return {"success": False, "tool_calls": tool_calls}

    @staticmethod
    def _summarize_result(execution: dict) -> str:
        """Produce a short, model-friendly summary of a tool execution."""
        if execution.get("success"):
            result = execution.get("result")
            if isinstance(result, dict):
                detail = (
                    result.get("result")
                    if result.get("result") is not None
                    else result.get("utc_time")
                    if result.get("utc_time") is not None
                    else result.get("content")
                    if result.get("content") is not None
                    else None
                )
                if detail is not None:
                    return str(detail)[:800]
                return json.dumps(result)[:500]
            return str(result)[:500]
        return f"error: {execution.get('error', 'Tool execution failed.')}"

    def _get_tool_execution_summaries(self) -> str:
        """Get a summary of all tool executions for model context in multi-tool workflows."""
        if not self._tool_execution_history:
            return ""
        parts = []
        for i, entry in enumerate(self._tool_execution_history, 1):
            tool_name = entry["name"]
            status = entry["status"]
            result = entry.get("result")
            if status == "success" and isinstance(result, dict):
                rval = result.get("result") or result.get("utc_time") or str(result)[:100]
                parts.append(f"Tool {i} ({tool_name}) succeeded: {rval}")
            elif status == "success":
                parts.append(f"Tool {i} ({tool_name}) succeeded")
            else:
                err = (
                    entry.get("execution", {}).get("error", "failed")
                    if isinstance(entry.get("execution"), dict)
                    else "failed"
                )
                parts.append(f"Tool {i} ({tool_name}) failed: {err}")
        return "Prior tool executions: " + "; ".join(parts)