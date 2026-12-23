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

import copy
import json
import logging
import re
import uuid
from typing import TYPE_CHECKING, Any, Callable, Dict, Iterable, List, Optional, Sequence

from app.agents.observation import Observation, ObservationBatch
from app.agents.planner import validate_tool_arguments
from app.agents.tool_chain import (
    ChainLink,
    ChainResolutionError,
    build_chain_context,
    build_chain_summary,
    contains_references,
    is_full_reference,
    is_reference_string,
    resolve_arguments_with_metadata,
)
from app.services.tool_execution_service import ToolExecutionService
from app.tools.tool_registry import get_tool, list_tools

if TYPE_CHECKING:  # pragma: no cover - typing only
    from app.agents.tool_selector import (
        ToolSelection,
        ToolSelectionContext,
        ToolSelector,
    )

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

def build_tool_system_prompt(
    tools: Optional[Sequence[dict]] = None,
    *,
    gated_tools: Optional[Sequence[dict]] = None,
    selection_note: str = "",
    enable_chaining: bool = True,
) -> str:
    """Return a system prompt that teaches the model to use exposed tools.

    When ``tools`` is omitted the prompt lists every registered tool (legacy
    behaviour). The tool selector passes only the request-relevant schemas so
    the model sees a small, dynamic tool set; confirmation-gated tools are
    listed separately and never run without approval.
    """
    tool_list = list_tools() if tools is None else list(tools)
    tools_payload = json.dumps(tool_list, indent=2)
    parts = [
        "You are ChatGenius AI, a helpful assistant with access to tools. ",
        "Use a tool only when it is genuinely useful for the user's request. ",
        "Available tools (JSON):\n",
        f"{tools_payload}\n",
    ]
    if gated_tools:
        gated_payload = json.dumps(list(gated_tools), indent=2)
        parts.append(
            "\nConfirmation-gated tools (JSON) — these require explicit user "
            "approval before the backend runs them; you may request one but "
            "never assume it ran without approval:\n"
            f"{gated_payload}\n"
        )
    if not tool_list and gated_tools:
        parts.append(
            "\nNo autonomous tools are available for this request; only the "
            "confirmation-gated tools above may be requested.\n"
        )
    elif not tool_list and not gated_tools:
        parts.append(
            "\nNo tools are available for this request; answer directly.\n"
        )
    if selection_note:
        parts.append(f"\nTool selection note: {selection_note}\n")
    parts.append(
        "\nRules:\n"
        "1. If a tool can answer the request, emit exactly one tool call "
        "using this format and nothing else:\n"
        '   <TOOL_CALL>\n'
        '   {"name": "tool_name", "arguments": { ... }}\n'
        "   </TOOL_CALL>\n"
        "2. Fill ``arguments`` with values matching each tool's input schema. "
        "For the calculator, convert the user's words into a safe arithmetic "
        "expression (e.g. \"15% of 2,500\" becomes \"0.15 * 2500\").\n"
        "3. Never invent tools or arguments not present in the schemas above. "
        "Only the tools exposed for this request may be called.\n"
        "4. After a tool result is returned, continue: run another tool if "
        "needed, or give your final answer in plain text.\n"
        "5. If no tool applies, answer directly in plain text without any "
        "<TOOL_CALL> block.\n"
        "6. Never ask the user for confirmation; the backend handles that.\n"
        "7. Confirmation-gated tools are never executed automatically; the "
        "backend asks the user first.\n"
    )
    if enable_chaining:
        parts.append(
            "8. Multi-step chaining: to pass an earlier tool call's output "
            "into a later tool argument, use an output reference such as "
            "{{step_1.result.result}}, {{step_1.result.content}}, or "
            "{{last.result.result}}. step_N refers to the Nth executed tool "
            "call in this turn; the backend resolves references before "
            "execution and rejects references to failed or missing results.\n"
        )
    return "".join(parts)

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


def validate_tool_call(
    tool_call: dict,
    allowed_tools: Optional[Iterable[str]] = None,
) -> None:
    """Validate a suggested tool call against the backend registry.

    The registry is the security authority: unknown tools and malformed
    arguments are rejected here before anything is executed. When
    ``allowed_tools`` is supplied (the dynamic selection exposed for the
    request), autonomous tools outside that set are rejected as well.
    Confirmation-gated tools still reach the explicit approval gate rather
    than being executed.
    """
    name = tool_call.get("name")
    if not isinstance(name, str) or not name.strip():
        raise FunctionCallingError("Tool name is required.")
    tool = get_tool(name)
    if tool is None:
        raise FunctionCallingError(f"Unknown tool: {name}")
    if allowed_tools is not None and not tool.get(
        "requires_confirmation", False
    ):
        allowed = set(allowed_tools)
        if name not in allowed:
            raise FunctionCallingError(
                f"Tool {name} is not available for this request."
            )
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
        if is_reference_string(value):
            # Chained output references are resolved (and then re-validated)
            # immediately before execution. An embedded reference stays a
            # string; a full reference may resolve to any type.
            if not is_full_reference(value) and prop_type != "string":
                raise FunctionCallingError(
                    f"Tool {tool_label} argument '{key}' must be of type "
                    f"{prop_type}."
                )
            continue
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
        enable_chaining: bool = True,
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
        self.enable_chaining = bool(enable_chaining)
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
        selection: Optional["ToolSelection"] = None,
        selection_context: Optional["ToolSelectionContext"] = None,
        tool_selector: Optional["ToolSelector"] = None,
    ) -> dict:
        """Run the AI function calling loop.

        Calls ``emit(event_name, payload)`` for every SSE event the client
        should receive (``tool_selection``, ``tool_start``, ``tool_result``,
        ``tool_error``, ``confirmation_required``, ``token``, ``done``).

        ``selection`` / ``selection_context`` / ``tool_selector`` enable
        request-aware dynamic tool calling: each step composes a system prompt
        with only the currently selected tool schemas, validates model
        proposals against that exposure set, and refreshes the selection from
        observed tool results.

        Returns a dict describing the outcome for the caller to persist.
        """
        tool_calls = []
        iterations: List[Dict[str, Any]] = []
        seen_call_signatures: set = set()
        self._tool_execution_history = []  # Track tool executions for multi-tool workflows
        conversation_messages = [dict(message) for message in messages]
        current_selection = selection
        selections_seen: List[Any] = []
        succeeded_tools: List[str] = []
        observations: List[str] = []
        observation_records: List[Observation] = []
        chain_links: List[ChainLink] = []
        chain_id = f"chain_{uuid.uuid4().hex[:8]}"
        base_message = (
            getattr(selection_context, "message", "")
            if selection_context is not None
            else ""
        )

        def record_iteration(
            step_number: int,
            action: str,
            status: str,
            *,
            tool_name: Optional[str] = None,
            arguments: Optional[dict] = None,
            message: str = "",
            result_summary: Optional[str] = None,
            error: Optional[str] = None,
        ) -> None:
            outcome: Dict[str, Any] = {}
            if tool_name:
                outcome = {
                    "name": tool_name,
                    "arguments": arguments or {},
                    "status": status,
                }
                if result_summary:
                    outcome["result_summary"] = result_summary
                if error:
                    outcome["error"] = error
            iteration_record = {
                "iteration": step_number,
                "iteration_id": f"step_{step_number}",
                "action": action,
                "status": status,
                "reason": message,
                "tool_names": [tool_name] if tool_name else [],
                "outcomes": [outcome] if outcome else [],
                "reflection": {
                    "verdict": (
                        "complete"
                        if action == "complete"
                        else "abort"
                        if action in ("abort", "error")
                        else "continue"
                    ),
                    "reason": message,
                },
            }
            iterations.append(iteration_record)
            emit("loop_iteration", dict(iteration_record))

        def result_payload(
            *,
            success: bool,
            loop_status: str,
            stop_reason: str,
            **extra: Any,
        ) -> dict:
            return {
                "success": success,
                "tool_calls": tool_calls,
                "iterations": iterations,
                "observations": ObservationBatch(
                    observation_records
                ).to_dict(),
                "loop_status": loop_status,
                "stop_reason": stop_reason,
                "tool_selection": selection_dict(current_selection),
                "tool_selections": [
                    selection_dict(item) for item in selections_seen
                ],
                "tool_chain": build_chain_summary(chain_id, chain_links),
                **extra,
            }

        def record_selection(value: Any) -> None:
            if value is None:
                return
            value_id = getattr(value, "selection_id", None)
            if value_id is not None and any(
                getattr(item, "selection_id", None) == value_id
                for item in selections_seen
            ):
                return
            selections_seen.append(value)

        def selection_dict(value: Any) -> Optional[dict]:
            if value is None:
                return None
            try:
                return value.to_dict()
            except Exception:  # pragma: no cover - defensive
                return None

        def selection_signature(value: Any) -> Any:
            return getattr(value, "signature", None)

        record_selection(current_selection)

        for step in range(self.max_steps + 1):
            is_final_step = step == self.max_steps

            # Refresh the dynamic selection after observations (or compute it
            # initially when only a selector/context was supplied).
            if (
                tool_selector is not None
                and selection_context is not None
                and (current_selection is None or step > 0)
            ):
                try:
                    if base_message:
                        observation_text = "\n".join(observations[-5:])
                        selection_context.message = (
                            f"{base_message}\n\nTool observations:\n"
                            f"{observation_text}"
                            if observation_text
                            else base_message
                        )
                    if hasattr(selection_context, "used_tools"):
                        selection_context.used_tools = list(succeeded_tools)
                    refreshed = tool_selector.select(selection_context)
                    if current_selection is None:
                        current_selection = refreshed
                        record_selection(current_selection)
                    else:
                        from app.agents.tool_selector import (
                            merge_tool_selections,
                        )

                        previous = current_selection
                        previous_signature = selection_signature(previous)
                        current_selection = merge_tool_selections(
                            previous, refreshed
                        )
                        record_selection(current_selection)
                        if (
                            selection_signature(current_selection)
                            != previous_signature
                        ):
                            emit(
                                "tool_selection",
                                {
                                    **(selection_dict(current_selection) or {}),
                                    "refresh": True,
                                    "step": step + 1,
                                },
                            )
                except Exception as error:  # pragma: no cover - defensive
                    logger.warning(
                        "Dynamic tool selection refresh failed; keeping "
                        "the previous selection (%s).",
                        type(error).__name__,
                    )

            effective_messages = self._compose_messages(
                conversation_messages,
                current_selection,
                enable_chaining=self.enable_chaining,
            )
            try:
                response = self.generate_fn(effective_messages, model)
            except Exception as error:
                logger.warning(
                    "AI generation failed during function calling (%s)",
                    type(error).__name__,
                )
                error_message = (
                    "The AI provider could not answer during tool use. "
                    "Check that the selected AI provider is configured and "
                    "running."
                )
                record_iteration(
                    step + 1, "error", "failed", message=error_message
                )
                emit(
                    "error",
                    {"success": False, "message": error_message},
                )
                return result_payload(
                    success=False,
                    loop_status="failed",
                    stop_reason=error_message,
                    message=error_message,
                )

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
                    for chunk in self.stream_fn(effective_messages, model):
                        if chunk:
                            full_chunks.append(chunk)
                            emit("token", {"content": chunk})
                except Exception as error:
                    # Never log raw provider exception text; partial tokens
                    # already emitted are kept and never re-requested.
                    logger.warning(
                        "AI streaming failed during function calling (%s)",
                        type(error).__name__,
                    )
                    error_message = (
                        "The AI provider could not finish the answer. "
                        "Check that the selected AI provider is configured "
                        "and running."
                    )
                    partial_answer = "".join(full_chunks).strip()
                    record_iteration(
                        step + 1, "error", "failed", message=error_message
                    )
                    emit(
                        "error",
                        {
                            "success": False,
                            "message": error_message,
                            "partial": bool(partial_answer),
                        },
                    )
                    return result_payload(
                        success=False,
                        loop_status="failed",
                        stop_reason=error_message,
                        message=error_message,
                        partial_answer=partial_answer,
                        partial=bool(partial_answer),
                    )

                answer = "".join(full_chunks).strip() or answer_text
                stop_reason = "Final answer produced."
                record_iteration(
                    step + 1,
                    "complete",
                    "completed",
                    message=stop_reason,
                )
                return result_payload(
                    success=True,
                    loop_status="completed",
                    stop_reason=stop_reason,
                    answer=answer,
                    provider=response.get("provider", "ollama"),
                    model=response.get("model", model),
                )

            # A tool call was requested. Validate via the registry (security
            # authority) and the currently exposed exposure set first.
            allowed_names = (
                current_selection.exposed_tool_names
                if current_selection is not None
                else None
            )
            try:
                validate_tool_call(tool_call, allowed_tools=allowed_names)
            except FunctionCallingError as exc:
                emit("tool_error", {"success": False, "message": str(exc)})
                record_iteration(
                    step + 1,
                    "continue",
                    "rejected",
                    message=str(exc),
                )
                conversation_messages.append({"role": "assistant", "content": content})
                conversation_messages.append(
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
            template_arguments = copy.deepcopy(arguments)
            next_step_id = f"step_{len(tool_calls) + 1}"
            chain_metadata: Optional[Dict[str, Any]] = None
            pending_chain_links: List[ChainLink] = []

            # Resolve output references ({{step_1.result.result}}, {{last...}})
            # against earlier executed calls in this turn. Resolution is
            # strict and the resolved arguments are re-validated against the
            # registry schema before anything executes.
            if contains_references(arguments):
                if not self.enable_chaining:
                    chain_error_message = (
                        "Tool chaining is disabled; output references are "
                        "not allowed."
                    )
                    emit(
                        "chain_error",
                        {
                            "success": False,
                            "step_id": next_step_id,
                            "tool_name": tool_name,
                            "tool": tool_name,
                            "template_arguments": template_arguments,
                            "stage": "disabled",
                            "message": chain_error_message,
                            "error": chain_error_message,
                        },
                    )
                    emit(
                        "tool_error",
                        {
                            "success": False,
                            "tool_name": tool_name,
                            "message": chain_error_message,
                        },
                    )
                    record_iteration(
                        step + 1,
                        "continue",
                        "rejected",
                        tool_name=tool_name,
                        arguments=template_arguments,
                        message=chain_error_message,
                    )
                    conversation_messages.append(
                        {"role": "assistant", "content": content}
                    )
                    conversation_messages.append(
                        {
                            "role": "user",
                            "content": (
                                f"{chain_error_message} Call the tool with "
                                "literal arguments or answer directly."
                            ),
                        }
                    )
                    continue

                chain_context = build_chain_context(
                    self._tool_execution_history
                )
                try:
                    resolution = resolve_arguments_with_metadata(
                        arguments, chain_context
                    )
                except ChainResolutionError as exc:
                    chain_error_message = (
                        f"Tool chain resolution failed: {exc}"
                    )
                    emit(
                        "chain_error",
                        {
                            "success": False,
                            "step_id": next_step_id,
                            "tool_name": tool_name,
                            "tool": tool_name,
                            "template_arguments": template_arguments,
                            "stage": "resolution",
                            "message": chain_error_message,
                            "error": chain_error_message,
                        },
                    )
                    emit(
                        "tool_error",
                        {
                            "success": False,
                            "tool_name": tool_name,
                            "message": chain_error_message,
                        },
                    )
                    record_iteration(
                        step + 1,
                        "continue",
                        "rejected",
                        tool_name=tool_name,
                        arguments=template_arguments,
                        message=chain_error_message,
                    )
                    conversation_messages.append(
                        {"role": "assistant", "content": content}
                    )
                    conversation_messages.append(
                        {
                            "role": "user",
                            "content": (
                                f"{chain_error_message} Use references to "
                                "earlier executed tool calls (step_1, step_2, "
                                "... or last) and try again, or answer "
                                "directly without tools."
                            ),
                        }
                    )
                    continue

                resolved_arguments = resolution.arguments
                try:
                    validate_tool_call(
                        {"name": tool_name, "arguments": resolved_arguments},
                        allowed_tools=allowed_names,
                    )
                    semantic_ok, semantic_error = validate_tool_arguments(
                        tool_name, resolved_arguments
                    )
                    if not semantic_ok:
                        raise FunctionCallingError(
                            semantic_error or "Invalid tool arguments."
                        )
                except FunctionCallingError as exc:
                    chain_error_message = (
                        f"Resolved arguments for {tool_name} are invalid: "
                        f"{exc}"
                    )
                    emit(
                        "chain_error",
                        {
                            "success": False,
                            "step_id": next_step_id,
                            "tool_name": tool_name,
                            "tool": tool_name,
                            "arguments": resolved_arguments,
                            "template_arguments": template_arguments,
                            "stage": "validation",
                            "message": chain_error_message,
                            "error": chain_error_message,
                        },
                    )
                    emit(
                        "tool_error",
                        {
                            "success": False,
                            "tool_name": tool_name,
                            "message": chain_error_message,
                        },
                    )
                    record_iteration(
                        step + 1,
                        "continue",
                        "rejected",
                        tool_name=tool_name,
                        arguments=resolved_arguments,
                        message=chain_error_message,
                    )
                    conversation_messages.append(
                        {"role": "assistant", "content": content}
                    )
                    conversation_messages.append(
                        {
                            "role": "user",
                            "content": (
                                f"{chain_error_message} Provide arguments "
                                "that resolve to valid values for the tool, "
                                "or answer directly."
                            ),
                        }
                    )
                    continue

                for resolved_reference in resolution.resolved_references:
                    link = ChainLink(
                        from_step=resolved_reference.get("step_id", ""),
                        to_step=next_step_id,
                        path=resolved_reference.get("path", ""),
                        reference=resolved_reference.get("reference", ""),
                        argument_path=resolved_reference.get(
                            "argument_path", "$"
                        ),
                    )
                    if link not in pending_chain_links:
                        pending_chain_links.append(link)
                chain_metadata = {
                    "references": list(resolution.resolved_references),
                    "links": [link.to_dict() for link in pending_chain_links],
                    "reference_count": len(resolution.references),
                    "template_arguments": template_arguments,
                }
                arguments = resolved_arguments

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
                        "template_arguments": template_arguments,
                        "message": (
                            f"Approval required before running {tool_name}."
                        ),
                    },
                )
                approval = (
                    on_confirm(
                        {"name": tool_name, "arguments": arguments}
                    )
                    if on_confirm is not None
                    else False
                )
                if approval is not True:
                    denial_message = (
                        "Tool execution requires approval and was not run."
                    )
                    emit(
                        "tool_error",
                        {
                            "success": False,
                            "tool_name": tool_name,
                            "message": denial_message,
                        },
                    )
                    record_iteration(
                        step + 1,
                        "continue",
                        "blocked",
                        tool_name=tool_name,
                        arguments=arguments,
                        message=denial_message,
                    )
                    conversation_messages.append({"role": "assistant", "content": content})
                    conversation_messages.append(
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

            # Loop guard: never execute the exact same (tool, arguments)
            # call twice in one turn. Repeated failures/identical calls are
            # almost always a stuck model loop and waste tool budget.
            try:
                call_signature = (
                    f"{tool_name}|"
                    + json.dumps(
                        arguments or {},
                        sort_keys=True,
                        separators=(",", ":"),
                        default=str,
                    )
                )
            except Exception:  # pragma: no cover - defensive
                call_signature = f"{tool_name}|{arguments!r}"
            if call_signature in seen_call_signatures:
                duplicate_message = (
                    f"Repeated identical tool call for {tool_name} was "
                    "blocked to prevent a loop. Use the earlier result or "
                    "answer the user directly."
                )
                emit(
                    "tool_error",
                    {
                        "success": False,
                        "tool_name": tool_name,
                        "message": duplicate_message,
                    },
                )
                record_iteration(
                    step + 1,
                    "continue",
                    "rejected",
                    tool_name=tool_name,
                    arguments=arguments,
                    message=duplicate_message,
                )
                conversation_messages.append(
                    {"role": "assistant", "content": content}
                )
                conversation_messages.append(
                    {
                        "role": "user",
                        "content": (
                            f"{duplicate_message} Give your final answer "
                            "now using the observations already available."
                        ),
                    }
                )
                continue

            if chain_metadata is not None:
                chain_links.extend(pending_chain_links)
                emit(
                    "chain_resolved",
                    {
                        "step_id": next_step_id,
                        "tool_name": tool_name,
                        "tool": tool_name,
                        "arguments": arguments,
                        "template_arguments": template_arguments,
                        "references": chain_metadata["references"],
                        "links": chain_metadata["links"],
                        "reference_count": chain_metadata["reference_count"],
                    },
                )

            # Emit the running state so the UI can show tool activity.
            start_payload: Dict[str, Any] = {
                "tool_name": tool_name,
                "arguments": arguments,
                "status": "running",
            }
            if chain_metadata is not None:
                start_payload["template_arguments"] = template_arguments
                start_payload["chain"] = chain_metadata
            emit("tool_start", start_payload)

            # Execute via the service layer: validation + audit log.
            seen_call_signatures.add(call_signature)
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
            if chain_metadata is not None:
                call_record["template_arguments"] = template_arguments
                call_record["chain"] = chain_metadata
            if execution.get("success"):
                call_record["result_summary"] = self._summarize_result(
                    execution
                )
            elif execution.get("error"):
                call_record["error"] = execution.get("error")

            tool_calls.append(call_record)

            # Track execution in per-call history for multi-tool workflow awareness
            history_entry: Dict[str, Any] = {
                "step_id": next_step_id,
                "name": tool_name,
                "arguments": arguments,
                "execution_id": execution.get("execution_id"),
                "status": execution_status,
                "result": execution.get("result"),
                "error": execution.get("error"),
            }
            if chain_metadata is not None:
                history_entry["chain"] = chain_metadata
            self._tool_execution_history.append(history_entry)

            result_event: Dict[str, Any] = {
                "tool_name": tool_name,
                "arguments": arguments,
                "execution": execution,
                "status": execution_status,
            }
            if chain_metadata is not None:
                result_event["template_arguments"] = template_arguments
                result_event["chain"] = chain_metadata
            emit("tool_result", result_event)

            # Record a structured observation for downstream reflection and
            # emit it so the UI can show observed tool facts.
            observation = Observation.from_tool_call(call_record)
            observation_records.append(observation)
            emit(
                "observation",
                {
                    "step": step + 1,
                    "success": observation.success,
                    "tool": observation.tool,
                    "tool_name": observation.tool,
                    "status": observation.status,
                    "summary": observation.summary,
                    "facts": list(observation.facts),
                    "retryable": observation.retryable,
                    "error": observation.error,
                },
            )

            # Feed the outcome back to the model so it can continue the
            # workflow (another tool) or compose the final answer.
            outcome_summary = self._summarize_result(execution)
            record_iteration(
                step + 1,
                "continue",
                execution_status,
                tool_name=tool_name,
                arguments=arguments,
                message=(
                    f"Observed result from {tool_name}."
                    if execution.get("success")
                    else f"{tool_name} failed: {outcome_summary}"
                ),
                result_summary=(
                    outcome_summary if execution.get("success") else None
                ),
                error=(
                    None if execution.get("success") else outcome_summary
                ),
            )
            if execution.get("success"):
                if tool_name not in succeeded_tools:
                    succeeded_tools.append(tool_name)
                observations.append(
                    f"Tool {tool_name} succeeded: {outcome_summary}"
                )
            else:
                observations.append(
                    f"Tool {tool_name} failed: {outcome_summary}"
                )
            conversation_messages.append({"role": "assistant", "content": content})
            conversation_messages.append(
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
        cap_message = (
            "Tool use reached its step limit. I'll answer with what I have "
            "so far."
        )
        record_iteration(
            self.max_steps + 1, "abort", "max_iterations", message=cap_message
        )
        emit(
            "error",
            {"success": False, "message": cap_message},
        )
        return result_payload(
            success=False,
            loop_status="max_iterations",
            stop_reason=cap_message,
            message=cap_message,
        )

    @staticmethod
    def _compose_messages(
        messages: list,
        selection: Optional["ToolSelection"],
        enable_chaining: bool = True,
    ) -> list:
        """Return messages with a dynamic system prompt for ``selection``."""
        if selection is None:
            return list(messages)
        try:
            tools = selection.autonomous_definitions
            gated = selection.gated_definitions
            note = selection.prompt_note
        except AttributeError:  # pragma: no cover - duck-typed fallback
            return list(messages)

        tool_prompt = build_tool_system_prompt(
            tools,
            gated_tools=gated,
            selection_note=note,
            enable_chaining=enable_chaining,
        )
        composed: List[Dict[str, Any]] = []
        if (
            messages
            and isinstance(messages[0], dict)
            and messages[0].get("role") == "system"
        ):
            base_content = messages[0].get("content", "") or ""
            combined = (
                f"{tool_prompt}\n\n{base_content}"
                if base_content.strip()
                else tool_prompt
            )
            composed.append({"role": "system", "content": combined})
            composed.extend(messages[1:])
        else:
            composed.append({"role": "system", "content": tool_prompt})
            composed.extend(messages)
        return composed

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