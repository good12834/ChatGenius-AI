"""Planning and task-decomposition stage of the Agent Core.

The planner turns a user request into an :class:`ExecutionPlan` – an ordered
task graph of :class:`PlanStep` objects with *real* validated arguments.

It supports three complementary strategies:

1. **Deterministic decomposition** – the request is split into clauses, each
   clause is matched against registered, autonomously executable tools
   (calculation, current date/time, attached-document reading), and explicit
   sequencing (``then`` / ``after that``) becomes task dependencies.
2. **Model-assisted planning** – :meth:`AgentPlanner.plan_with_model` asks the
   model for a JSON task graph and validates every suggested task against the
   tool registry schema, allowlist, argument rules, dependencies, and cycles.
3. **Empty plan fallback** – when nothing matches, an empty plan is returned
   and the orchestrator falls back to model-driven function calling.

Security boundary: the planner never executes tools, and only ever emits
steps for tools that are registered in the backend registry, do not require
confirmation, and receive schema-valid arguments.
"""

from __future__ import annotations

import json
import re
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

from app.agents.contracts import (
    AgentPhase,
    AgentState,
    ExecutionPlan,
    PlanStep,
    Reflection,
    StepOutcome,
    TaskStatus,
)
from app.agents.tool_chain import (
    apply_chain_dependencies,
    contains_references,
    extract_references,
    find_malformed_references,
    is_full_reference,
    is_reference_string,
    rewrite_reference_tokens,
    sanitize_references_for_validation,
)
from app.tools.calculator_tool import calculate

MAX_PLAN_STEPS = 5
MAX_STEP_RETRIES = 2

# ---------------------------------------------------------------------------
# Deterministic detectors
# ---------------------------------------------------------------------------

_TIME_PATTERNS = (
    r"\bwhat time is it\b",
    r"\bwhat(?:'s| is) the (?:current )?time\b",
    r"\bcurrent time\b",
    r"\btime now\b",
    r"\bwhat(?:'s| is) today'?s date\b",
    r"\bwhat(?:'s| is) the (?:current )?date\b",
    r"\bwhat (?:day|date) is it\b",
    r"\bcurrent (?:date|day)\b",
    r"\bdate today\b",
    r"\btoday'?s date\b",
    r"\btell me the (?:current )?time\b",
    r"\bwhat day is today\b",
)

_FILE_INTENT_PATTERNS = (
    r"\bread\b",
    r"\bopen\b",
    r"\bsummari[sz]e\b",
    r"\banaly[sz]e\b",
    r"\bexplain\b",
    r"\bcontents?\b",
    r"\bwhat(?:'s| is) in\b",
    r"\bshow me\b",
    r"\binspect\b",
)

_FILENAME_RE = re.compile(
    r"([\w\-. ]+\.(?:txt|csv|md|json|log|pdf|docx))", re.IGNORECASE
)

_PERCENT_OF_RE = re.compile(
    r"(\d[\d,]*(?:\.\d+)?)\s*%\s*of\s*(\d[\d,]*(?:\.\d+)?)", re.IGNORECASE
)

_PROMPT_MATH_RE = re.compile(
    r"(?:calculate|compute|evaluate|solve|what\s+is|what's|how\s+much\s+is)"
    r"\s+(.+)$",
    re.IGNORECASE,
)

_MATH_SUBSTRING_RE = re.compile(
    # ``:`` is excluded so timestamps such as ``12:21:51.517194+00:00`` are
    # never mistaken for arithmetic expressions.
    r"(?<![\w.:])[-+]?[\d(][\d\s+\-*/().%]*[+\-*/%][\d\s+\-*/().%]*"
)

_ALLOWED_EXPRESSION_RE = re.compile(r"^[\d\s()+\-*/%.]+$")
_DATE_LIKE_RE = re.compile(r"^\d{4}[-/]\d{1,2}(?:[-/]\d{1,2})?$")

_WORD_OPERATORS = (
    (r"\bplus\b", "+"),
    (r"\bminus\b", "-"),
    (r"\btimes\b|\bmultiplied by\b|\bmultiply by\b", "*"),
    (r"\bdivided by\b|\bover\b", "/"),
)

# Clause connectors. Sequence connectors create dependency edges; plain
# "and"/"also" split independent tasks. Filenames and arithmetic never contain
# these standalone connectors due to the surrounding whitespace/boundaries.
_CONNECTOR_RE = re.compile(
    r"(?:,\s*)?\b(and\s+then|then|after\s+that|afterwards|next|finally|"
    r"also|and)\b,?\s+",
    re.IGNORECASE,
)
_SEQUENCE_CONNECTORS = {
    "and then",
    "then",
    "after that",
    "afterwards",
    "next",
    "finally",
}
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?;])\s+|\n+")
_DEPENDENCY_PHRASES = re.compile(
    r"\b(?:after that|afterwards|using (?:that|the result|those results?)|"
    r"based on (?:that|the result)|from (?:that|the result)|"
    r"the previous result|previous result|the result above|"
    r"using the file|from the file)\b",
    re.IGNORECASE,
)

_MODEL_PLAN_MAX_ID = 40


def _normalize_word_operators(text: str) -> str:
    normalized = text
    for pattern, symbol in _WORD_OPERATORS:
        normalized = re.sub(pattern, f" {symbol} ", normalized, flags=re.I)
    return normalized


def _clean_expression(candidate: str) -> Optional[str]:
    """Normalize and validate a candidate arithmetic expression."""
    if not candidate:
        return None

    expression = candidate.strip().rstrip("?.!,;:")
    # Drop grouping characters that may cling to a number.
    expression = expression.replace(",", "")
    expression = re.sub(r"[$€£]", "", expression)
    expression = re.sub(r"\s+", " ", expression).strip()

    if not expression or not _ALLOWED_EXPRESSION_RE.match(expression):
        return None
    if not re.search(r"\d", expression):
        return None
    if not re.search(r"[+\-*/%]", expression):
        return None

    # Validate with the same safe evaluator used by the tool. This catches
    # syntax errors (e.g. "5 +") at planning time rather than execution time.
    try:
        calculate(expression)
    except Exception:
        return None
    return expression


def extract_arithmetic_expressions(message: str) -> List[str]:
    """Extract every distinct safe arithmetic expression in ``message``."""
    if not isinstance(message, str) or not message.strip():
        return []

    text = message.strip()
    expressions: List[str] = []

    def add(expression: Optional[str]) -> None:
        if expression and expression not in expressions:
            expressions.append(expression)

    # Mask percent-of spans so they are not scanned a second time as plain
    # arithmetic, while preserving their natural position in the request.
    masked_chars = list(text)
    for match in _PERCENT_OF_RE.finditer(text):
        percent = match.group(1).replace(",", "")
        value = match.group(2).replace(",", "")
        add(_clean_expression(f"({percent} / 100) * {value}"))
        for index in range(match.start(), match.end()):
            masked_chars[index] = " "

    normalized = _normalize_word_operators("".join(masked_chars))
    for match in _MATH_SUBSTRING_RE.finditer(normalized):
        raw = match.group(0).strip()
        if _DATE_LIKE_RE.match(raw):
            continue
        add(_clean_expression(raw))

    return expressions


def extract_arithmetic_expression(message: str) -> Optional[str]:
    """Extract the first safe arithmetic expression from natural language."""
    expressions = extract_arithmetic_expressions(message)
    return expressions[0] if expressions else None


_CHAIN_NUMBER = r"(\d+(?:\.\d+)?)"
_CHAIN_SUBJECT = (
    r"(?:(?:the|that|this)\s+)?(?:(?:previous|last)\s+)?"
    r"(?:result|answer|value|it)"
)
_CHAIN_MULTIPLY_RE = re.compile(
    r"\b(?:multiply|times)\s+" + _CHAIN_SUBJECT
    + r"\s+(?:by\s+)?" + _CHAIN_NUMBER + r"\b",
    re.IGNORECASE,
)
_CHAIN_DIVIDE_RE = re.compile(
    r"\bdivide\s+" + _CHAIN_SUBJECT + r"\s+by\s+" + _CHAIN_NUMBER + r"\b",
    re.IGNORECASE,
)
_CHAIN_ADD_RE = re.compile(
    r"\badd\s+" + _CHAIN_NUMBER + r"\s+to\s+" + _CHAIN_SUBJECT + r"\b",
    re.IGNORECASE,
)
_CHAIN_SUBTRACT_RE = re.compile(
    r"\bsubtract\s+" + _CHAIN_NUMBER + r"\s+from\s+" + _CHAIN_SUBJECT + r"\b",
    re.IGNORECASE,
)
_CHAIN_OPERATOR_RE = re.compile(
    r"\b(?:result|answer|value)\s*"
    r"(plus|minus|times|multiplied\s+by|divided\s+by|\*|/|\+|-)\s*"
    + _CHAIN_NUMBER + r"\b",
    re.IGNORECASE,
)


def _extract_chained_expression(
    message: str,
    previous_step_id: Optional[str],
) -> Optional[str]:
    """Turn phrases like "multiply the result by 3" into a reference expr."""

    if not previous_step_id or not isinstance(message, str):
        return None
    reference = f"{{{{{previous_step_id}.result.result}}}}"

    match = _CHAIN_MULTIPLY_RE.search(message)
    if match:
        return f"{reference} * {match.group(1)}"
    match = _CHAIN_DIVIDE_RE.search(message)
    if match:
        return f"{reference} / {match.group(1)}"
    match = _CHAIN_ADD_RE.search(message)
    if match:
        return f"{match.group(1)} + {reference}"
    match = _CHAIN_SUBTRACT_RE.search(message)
    if match:
        return f"{reference} - {match.group(1)}"
    match = _CHAIN_OPERATOR_RE.search(message)
    if match:
        operator = match.group(1).lower()
        operand = match.group(2)
        symbols = {
            "plus": "+",
            "minus": "-",
            "times": "*",
            "multiplied by": "*",
            "divided by": "/",
            "*": "*",
            "/": "/",
            "+": "+",
            "-": "-",
        }
        return f"{reference} {symbols.get(operator, '+')} {operand}"
    return None


def _wants_current_time(message: str) -> bool:
    return any(re.search(pattern, message, re.I) for pattern in _TIME_PATTERNS)


def split_request_clauses(message: str) -> List[Tuple[str, bool]]:
    """Split a request into ``(clause_text, is_sequential)`` tuples.

    Sentence boundaries always split. Conjunctions split into tasks as well;
    sequence connectors (``then``, ``after that``, ...) mark the following
    clause as depending on the previous clause's tasks.
    """
    if not isinstance(message, str) or not message.strip():
        return []

    clauses: List[Tuple[str, bool]] = []
    for sentence in _SENTENCE_SPLIT_RE.split(message.strip()):
        sentence = sentence.strip()
        if not sentence:
            continue

        position = 0
        pending_sequence = False
        for match in _CONNECTOR_RE.finditer(sentence):
            before = sentence[position : match.start()].strip()
            if before:
                clauses.append((before, pending_sequence))
                pending_sequence = False
            connector = re.sub(r"\s+", " ", match.group(1).lower())
            if connector in _SEQUENCE_CONNECTORS:
                pending_sequence = True
            position = match.end()
        tail = sentence[position:].strip()
        if tail:
            clauses.append((tail, pending_sequence))

    # Drop fragments that contain no letters/digits.
    return [
        (clause, sequential)
        for clause, sequential in clauses
        if re.search(r"[A-Za-z0-9]", clause)
    ]


def _matching_documents(
    message: str, documents: Optional[List[Dict[str, Any]]]
) -> List[Dict[str, Any]]:
    """Return every uploaded document the user is referring to in ``message``."""
    if not documents:
        return []

    matches: List[Dict[str, Any]] = []
    seen: set = set()

    def remember(document: Dict[str, Any]) -> None:
        key = (
            document.get("id"),
            document.get("stored_filename"),
            document.get("original_filename"),
        )
        if key not in seen:
            seen.add(key)
            matches.append(document)

    lowered = message.lower()
    for document in documents:
        names = (
            document.get("original_filename") or "",
            document.get("stored_filename") or "",
        )
        if any(name and name.lower() in lowered for name in names):
            remember(document)

    for explicit in _FILENAME_RE.finditer(message):
        target = explicit.group(1).strip().strip(".,;:")
        for document in documents:
            original = (document.get("original_filename") or "").strip()
            stored = (document.get("stored_filename") or "").strip()
            if target in (original, stored) or (
                original and target.lower() in original.lower()
            ):
                remember(document)

    if len(documents) == 1 and any(
        re.search(pattern, message, re.I) for pattern in _FILE_INTENT_PATTERNS
    ):
        remember(documents[0])

    return matches


def _matching_document(
    message: str, documents: Optional[List[Dict[str, Any]]]
):
    """Return the first uploaded document the user is referring to, if any."""
    matches = _matching_documents(message, documents)
    return matches[0] if matches else None


# ---------------------------------------------------------------------------
# Tool-schema validation shared by deterministic and model-assisted plans
# ---------------------------------------------------------------------------

_TYPE_CHECKS = {
    "string": lambda value: isinstance(value, str),
    "integer": lambda value: isinstance(value, int) and not isinstance(value, bool),
    "number": lambda value: isinstance(value, (int, float))
    and not isinstance(value, bool),
    "boolean": lambda value: isinstance(value, bool),
    "array": lambda value: isinstance(value, list),
    "object": lambda value: isinstance(value, dict),
}


def validate_tool_arguments(
    tool_name: str, arguments: Any
) -> Tuple[bool, Optional[str]]:
    """Validate arguments for a registered tool against its input schema."""
    from app.tools.tool_registry import TOOLS

    tool = TOOLS.get(tool_name)
    if tool is None:
        return False, f"Unknown tool: {tool_name}"
    if not isinstance(arguments, dict):
        return False, "Tool arguments must be an object."

    schema = tool.get("input_schema") or {}
    properties = schema.get("properties") or {}

    for required in schema.get("required") or []:
        if required not in arguments:
            return False, f"Missing required argument: {required}"

    if schema.get("additionalProperties") is False:
        extra = [key for key in arguments if key not in properties]
        if extra:
            return False, f"Unexpected argument(s): {', '.join(extra)}"

    for key, value in arguments.items():
        spec = properties.get(key)
        if not isinstance(spec, dict):
            continue
        expected = spec.get("type")
        has_reference = is_reference_string(value)
        if has_reference:
            malformed = find_malformed_references(value)
            if malformed:
                return (
                    False,
                    f"Argument '{key}' contains a malformed output reference "
                    f"{malformed[0]!r}.",
                )
            # Output references are resolved immediately before execution.
            # An embedded reference stays a string; a full reference may
            # resolve to any type, so defer the type/enum check until then.
            if not is_full_reference(value) and expected and expected != "string":
                return (
                    False,
                    f"Argument '{key}' must be of type {expected}.",
                )
        else:
            checker = _TYPE_CHECKS.get(expected)
            if checker is not None and not checker(value):
                return False, f"Argument '{key}' must be of type {expected}."
            if "enum" in spec and value not in spec["enum"]:
                return False, f"Argument '{key}' must be one of {spec['enum']}."

    # Tool-specific semantic validation at planning time.
    if tool_name == "calculator":
        expression = arguments.get("expression", "")
        if not isinstance(expression, str) or not expression.strip():
            return False, "A calculator expression is required."
        validation_expression = sanitize_references_for_validation(expression)
        if not _ALLOWED_EXPRESSION_RE.match(validation_expression.strip()):
            return False, "Calculator expression contains unsupported characters."
        try:
            calculate(validation_expression)
        except Exception:
            return False, "Calculator expression is not valid."

    if tool_name == "file_read":
        file_path = arguments.get("file_path", "")
        if not isinstance(file_path, str) or not file_path.strip():
            return False, "A file path is required."
        cleaned = (
            sanitize_references_for_validation(file_path)
            .strip()
            .replace("\\", "/")
        )
        if cleaned.startswith("/") or ".." in cleaned.split("/"):
            return False, "File path must be relative and stay inside uploads."

    return True, None


def _resolve_document_file_path(
    file_path: str,
    documents: Optional[List[Dict[str, Any]]],
    user_id: Optional[Any],
) -> str:
    """Map a model-provided filename to its stored user-scoped path."""
    if not documents or not isinstance(file_path, str):
        return file_path
    if contains_references(file_path):
        return file_path

    candidate = file_path.strip().replace("\\", "/")
    lowered = candidate.lower()
    for document in documents:
        original = str(document.get("original_filename") or "").strip()
        stored = str(document.get("stored_filename") or "").strip()
        if not stored:
            continue
        owner = document.get("user_id") or user_id
        scoped = f"{owner}/{stored}" if owner is not None else stored
        stored_base = stored.rsplit("/", 1)[-1]
        if lowered in (
            original.lower(),
            stored.lower(),
            stored_base.lower(),
        ):
            return scoped
        if candidate == scoped:
            return candidate
    return file_path


class AgentPlanner:
    """Builds execution plans, decomposes tasks, and reflects on outcomes."""

    def __init__(
        self,
        user_id: Optional[Any] = None,
        conversation_id: Optional[Any] = None,
        max_steps: int = MAX_PLAN_STEPS,
        enable_chaining: bool = True,
    ):
        self.user_id = user_id
        self.conversation_id = conversation_id
        self.max_steps = max_steps
        self.enable_chaining = bool(enable_chaining)
        self.state = AgentPhase.IDLE
        self.last_plan: Optional[ExecutionPlan] = None
        self.last_validation_errors: List[str] = []
        self.last_error: Optional[str] = None
        self.tool_execution_count = 0

    # -- available tools ---------------------------------------------------
    @staticmethod
    def available_tool_names() -> List[str]:
        """Registered tools that may be run autonomously (no confirmation)."""
        from app.tools.tool_registry import TOOLS

        return [
            name
            for name, tool in TOOLS.items()
            if tool.get("handler") is not None
            and not tool.get("requires_confirmation", False)
        ]

    @staticmethod
    def tool_definitions(
        available_tools: Optional[Iterable[str]] = None,
    ) -> List[Dict[str, Any]]:
        """Return JSON-safe definitions for autonomously available tools."""
        from app.tools.tool_registry import TOOLS

        allowed = set(AgentPlanner.available_tool_names())
        if available_tools is not None:
            allowed &= set(available_tools)
        definitions: List[Dict[str, Any]] = []
        for name in AgentPlanner.available_tool_names():
            if name not in allowed:
                continue
            tool = TOOLS[name]
            definitions.append(
                {
                    "name": name,
                    "description": tool.get("description", ""),
                    "input_schema": tool.get("input_schema", {}),
                }
            )
        return definitions

    @staticmethod
    def _is_tool_available(
        name: str,
        available_tools: Optional[Iterable[str]] = None,
    ) -> bool:
        registered = set(AgentPlanner.available_tool_names())
        if available_tools is not None:
            registered &= set(available_tools)
        return name in registered

    def _step(
        self,
        index: int,
        tool: str,
        arguments: Dict[str, Any],
        description: str,
        available_tools: Optional[Iterable[str]] = None,
        depends_on: Optional[List[str]] = None,
        optional: bool = False,
        max_retries: int = 0,
    ) -> Optional[PlanStep]:
        if not self._is_tool_available(tool, available_tools):
            return None
        valid, _error = validate_tool_arguments(tool, arguments)
        if not valid:
            return None
        return PlanStep(
            id=f"step_{index}",
            tool=tool,
            arguments=arguments,
            description=description,
            optional=optional,
            depends_on=list(depends_on or []),
            max_retries=max(0, min(int(max_retries), MAX_STEP_RETRIES)),
        )

    # -- deterministic planning -------------------------------------------
    def plan(
        self,
        message: str,
        *,
        available_tools: Optional[Iterable[str]] = None,
        documents: Optional[List[Dict[str, Any]]] = None,
    ) -> ExecutionPlan:
        """Decompose ``message`` into a deterministic task graph."""
        self.state = AgentPhase.PLANNING
        text = message if isinstance(message, str) else ""
        clauses = split_request_clauses(text)
        steps: List[PlanStep] = []
        intents: List[str] = []
        planned_file_paths: set = set()
        previous_clause_step_ids: List[str] = []
        previous_calculator_step: Optional[PlanStep] = None
        dependency_reasons: List[str] = []

        def add_intent(name: str) -> None:
            if name not in intents:
                intents.append(name)

        if not clauses and text.strip():
            clauses = [(text.strip(), False)]

        for clause_text, sequential in clauses:
            clause_steps: List[PlanStep] = []

            def add_step(
                tool: str,
                arguments: Dict[str, Any],
                description: str,
                *,
                depends_on: Optional[List[str]] = None,
            ) -> Optional[PlanStep]:
                if len(steps) + len(clause_steps) >= self.max_steps:
                    return None
                step_index = len(steps) + len(clause_steps) + 1
                step = self._step(
                    step_index,
                    tool,
                    arguments,
                    description,
                    available_tools,
                    depends_on=depends_on,
                )
                if step is not None:
                    clause_steps.append(step)
                return step

            time_requested = _wants_current_time(clause_text)
            expressions = extract_arithmetic_expressions(clause_text)
            matched_documents = _matching_documents(clause_text, documents)

            explicit_sequence = sequential or bool(
                _DEPENDENCY_PHRASES.search(clause_text)
            )
            if (
                not expressions
                and self.enable_chaining
                and previous_calculator_step is not None
            ):
                chained_expression = _extract_chained_expression(
                    clause_text,
                    previous_calculator_step.id,
                )
                if chained_expression:
                    expressions = [chained_expression]
            clause_dependencies = (
                list(previous_clause_step_ids)
                if explicit_sequence and previous_clause_step_ids
                else []
            )
            if clause_dependencies:
                dependency_reasons.append(
                    f"'{clause_text.strip()}' depends on earlier step(s)."
                )

            if time_requested:
                add_intent("current_info")
                add_step(
                    "current_time",
                    {},
                    "Get the current UTC date and time",
                    depends_on=clause_dependencies,
                )

            for expression in expressions:
                add_intent("calculation")
                add_step(
                    "calculator",
                    {"expression": expression},
                    f"Calculate {expression}",
                    depends_on=clause_dependencies,
                )

            for document in matched_documents:
                stored_filename = document.get("stored_filename")
                if not stored_filename:
                    continue
                owner = document.get("user_id") or self.user_id
                file_path = (
                    f"{owner}/{stored_filename}"
                    if owner is not None
                    else stored_filename
                )
                if file_path in planned_file_paths:
                    continue
                add_intent("file_read")
                step = add_step(
                    "file_read",
                    {"file_path": file_path},
                    (
                        "Read uploaded file "
                        f"{document.get('original_filename', stored_filename)}"
                    ),
                    depends_on=clause_dependencies,
                )
                if step is not None:
                    planned_file_paths.add(file_path)

            steps.extend(clause_steps)
            previous_clause_step_ids = [step.id for step in clause_steps]
            clause_calculators = [
                step for step in clause_steps if step.tool == "calculator"
            ]
            if clause_calculators:
                previous_calculator_step = clause_calculators[-1]

        steps = steps[: self.max_steps]
        for position, step in enumerate(steps, start=1):
            step.id = f"step_{position}"
        valid_ids = {step.id for step in steps}
        for step in steps:
            step.depends_on = [
                dependency
                for dependency in step.depends_on
                if dependency in valid_ids and dependency != step.id
            ]

        if not intents:
            intent = "general"
        elif len(intents) > 1 or len(steps) > 1 or len(clauses) > 1:
            intent = "multi_step"
        else:
            intent = intents[0]

        if steps:
            reasoning = (
                "Decomposed request into "
                f"{len(steps)} task(s) across {max(len(clauses), 1)} clause(s): "
                + ", ".join(step.tool for step in steps)
                + "."
            )
            if dependency_reasons:
                reasoning += " " + " ".join(dependency_reasons)
            source = "rule"
        else:
            reasoning = "No deterministic tool step matched; model decides."
            source = "empty"

        plan = ExecutionPlan(
            plan_id=f"plan_{uuid.uuid4().hex[:8]}",
            intent=intent,
            steps=steps,
            reasoning=reasoning,
            source=source,
        )
        if self.enable_chaining and plan.steps:
            plan = apply_chain_dependencies(plan)
        self.last_plan = plan
        return plan

    # Backwards-compatible alias used by the earlier chat route.
    def decompose(
        self,
        user_request: str,
        available_tools: Optional[List[str]] = None,
    ) -> ExecutionPlan:
        return self.plan(user_request, available_tools=available_tools)

    # -- model-assisted planning ------------------------------------------
    def build_planner_prompt(
        self,
        message: str,
        *,
        available_tools: Optional[Iterable[str]] = None,
        documents: Optional[List[Dict[str, Any]]] = None,
        extra_context: str = "",
    ) -> str:
        """Build the JSON-only prompt used for model-assisted decomposition."""
        tools = self.tool_definitions(available_tools)
        tool_lines = json.dumps(tools, ensure_ascii=False, indent=2)

        document_lines: List[Dict[str, Any]] = []
        for document in documents or []:
            stored_filename = document.get("stored_filename")
            if not stored_filename:
                continue
            owner = document.get("user_id") or self.user_id
            file_path = (
                f"{owner}/{stored_filename}"
                if owner is not None
                else stored_filename
            )
            document_lines.append(
                {
                    "original_filename": document.get("original_filename"),
                    "file_path": file_path,
                }
            )

        parts = [
            "You are the task planner for an AI agent. Decompose the user's "
            "request into a minimal ordered list of tool tasks.",
            "Rules:",
            f"- Use at most {self.max_steps} tasks.",
            "- Only use tools from the AVAILABLE TOOLS list.",
            "- Arguments must match the tool's input_schema exactly.",
            "- Never plan tools that require human confirmation.",
            "- Use depends_on with earlier step ids when a task needs an "
            "earlier task's result.",
            "- To pass an earlier step's output into a later step argument, "
            "use output references like {{step_1.result.result}} (calculator), "
            "{{step_1.result.content}} (file content), or "
            "{{step_1.result.date}} (current_time). References automatically "
            "create a dependency on that step.",
            "- If no tool is needed, return an empty steps list.",
            "- Respond with valid JSON only. No prose, no code fences.",
            'Format: {"intent": "short_intent", "reasoning": "why", '
            '"steps": [{"id": "step_1", "tool": "tool_name", '
            '"arguments": {}, "description": "what this does", '
            '"depends_on": [], "optional": false, "max_retries": 0}]}',
            f"AVAILABLE TOOLS:\n{tool_lines}",
        ]
        if document_lines:
            parts.append(
                "USER DOCUMENTS:\n"
                + json.dumps(document_lines, ensure_ascii=False, indent=2)
            )
        if extra_context:
            parts.append(f"EXTRA CONTEXT:\n{extra_context}")
        parts.append(f"USER REQUEST:\n{message}")
        return "\n\n".join(parts)

    def plan_with_model(
        self,
        message: str,
        generate_fn: Callable[[str], Any],
        *,
        available_tools: Optional[Iterable[str]] = None,
        documents: Optional[List[Dict[str, Any]]] = None,
        extra_context: str = "",
    ) -> ExecutionPlan:
        """Ask a model for a task plan and validate it before returning.

        ``generate_fn`` receives the planner prompt and may return a string,
        a dict with a ``content`` field, or an already-parsed plan object.
        Failures never raise: an empty plan is returned so the orchestrator can
        fall back to model-driven function calling.
        """
        self.last_error = None
        prompt = self.build_planner_prompt(
            message,
            available_tools=available_tools,
            documents=documents,
            extra_context=extra_context,
        )
        try:
            response = generate_fn(prompt)
        except Exception as exc:  # pragma: no cover - defensive
            self.last_error = str(exc)
            plan = ExecutionPlan(
                plan_id=f"plan_{uuid.uuid4().hex[:8]}",
                intent="general",
                steps=[],
                reasoning=f"Model planner failed: {exc}",
                source="empty",
            )
            self.last_plan = plan
            return plan

        if isinstance(response, dict):
            if "steps" in response:
                raw = response
            else:
                raw = response.get("content", "")
        else:
            raw = response

        return self.plan_from_model(
            raw,
            available_tools=available_tools,
            documents=documents,
            default_intent="model_plan",
        )

    def plan_from_model(
        self,
        raw_plan: Any,
        *,
        available_tools: Optional[Iterable[str]] = None,
        documents: Optional[List[Dict[str, Any]]] = None,
        default_intent: str = "model_plan",
    ) -> ExecutionPlan:
        """Validate and convert a model-proposed JSON plan into a safe plan."""
        self.state = AgentPhase.PLANNING
        self.last_validation_errors = []
        errors: List[str] = []

        data = self._parse_plan_payload(raw_plan)
        if data is None:
            return self._empty_model_plan("Model plan was not valid JSON.")

        if isinstance(data, list):
            data = {"steps": data}
        if not isinstance(data, dict):
            return self._empty_model_plan("Model plan must be a JSON object.")

        raw_steps = data.get("steps")
        if raw_steps is None:
            raw_steps = []
        if not isinstance(raw_steps, list):
            return self._empty_model_plan(
                "Model plan 'steps' must be a list."
            )

        candidates: List[Dict[str, Any]] = []
        for raw_index, raw_step in enumerate(raw_steps):
            if not isinstance(raw_step, dict):
                errors.append(f"Step {raw_index + 1}: not an object.")
                continue

            tool_name = (
                raw_step.get("tool")
                or raw_step.get("tool_name")
                or raw_step.get("name")
            )
            if not isinstance(tool_name, str) or not tool_name.strip():
                errors.append(f"Step {raw_index + 1}: missing tool name.")
                continue
            tool_name = tool_name.strip()

            if not self._is_tool_available(tool_name, available_tools):
                errors.append(
                    f"Step {raw_index + 1}: tool '{tool_name}' is not "
                    "available for autonomous use."
                )
                continue

            arguments = raw_step.get("arguments", raw_step.get("args", {}))
            if arguments is None:
                arguments = {}
            if isinstance(arguments, str):
                try:
                    arguments = json.loads(arguments)
                except Exception:
                    errors.append(
                        f"Step {raw_index + 1}: arguments are not valid JSON."
                    )
                    continue
            if not isinstance(arguments, dict):
                errors.append(
                    f"Step {raw_index + 1}: arguments must be an object."
                )
                continue
            arguments = dict(arguments)
            if contains_references(arguments) and not self.enable_chaining:
                errors.append(
                    f"Step {raw_index + 1}: tool chaining references are "
                    "disabled."
                )
                continue

            if tool_name == "file_read":
                arguments["file_path"] = _resolve_document_file_path(
                    arguments.get("file_path", ""),
                    documents,
                    self.user_id,
                )

            valid, error = validate_tool_arguments(tool_name, arguments)
            if not valid:
                errors.append(
                    f"Step {raw_index + 1}: invalid arguments for "
                    f"'{tool_name}': {error}"
                )
                continue

            raw_id = raw_step.get("id") or raw_step.get("step_id")
            max_retries = raw_step.get("max_retries", 0)
            if isinstance(max_retries, bool) or not isinstance(
                max_retries, int
            ):
                max_retries = 0
            max_retries = max(0, min(max_retries, MAX_STEP_RETRIES))

            candidates.append(
                {
                    "raw_index": raw_index,
                    "raw_id": raw_id if isinstance(raw_id, str) else None,
                    "tool": tool_name,
                    "arguments": arguments,
                    "description": str(
                        raw_step.get("description") or f"Run {tool_name}"
                    ),
                    "optional": bool(raw_step.get("optional", False)),
                    "max_retries": max_retries,
                    "raw_depends_on": raw_step.get(
                        "depends_on", raw_step.get("dependencies", [])
                    ),
                }
            )

        # Assign unique, safe ids while keeping maps from raw ids/indices.
        id_map: Dict[str, str] = {}
        index_map: Dict[int, str] = {}
        used_ids: set = set()
        for position, candidate in enumerate(candidates, start=1):
            candidate_id = candidate.get("raw_id")
            if not candidate_id or not re.fullmatch(
                r"[A-Za-z0-9_-]{1,%d}" % _MODEL_PLAN_MAX_ID,
                candidate_id,
            ):
                candidate_id = f"step_{position}"
            base_id = candidate_id
            suffix = 2
            while candidate_id in used_ids:
                candidate_id = f"{base_id}_{suffix}"
                suffix += 1
            used_ids.add(candidate_id)
            candidate["id"] = candidate_id
            index_map[candidate["raw_index"]] = candidate_id
            raw_id = candidate.get("raw_id")
            if raw_id and raw_id not in id_map:
                id_map[raw_id] = candidate_id

        valid_candidate_ids = {candidate["id"] for candidate in candidates}

        # Resolve output references ({{step_id.path}}) to canonical step ids
        # and turn them into implicit dependencies.  This runs after ids are
        # assigned so raw ids/indices can be rewritten safely.
        reference_viable: List[Dict[str, Any]] = []
        for candidate in candidates:
            references = extract_references(candidate["arguments"])
            if not references:
                candidate["chain_deps"] = []
                reference_viable.append(candidate)
                continue
            mapping: Dict[str, str] = {}
            chain_deps: List[str] = []
            references_ok = True
            for reference in references:
                target_id = self._resolve_plan_reference(
                    reference.step_id,
                    id_map=id_map,
                    index_map=index_map,
                    valid_ids=valid_candidate_ids,
                )
                if target_id is None:
                    errors.append(
                        f"Step {candidate['id']}: chain reference "
                        f"{reference.display} targets unknown step "
                        f"'{reference.step_id}'."
                    )
                    references_ok = False
                    break
                if target_id == candidate["id"]:
                    errors.append(
                        f"Step {candidate['id']}: chain reference "
                        f"{reference.display} cannot reference itself."
                    )
                    references_ok = False
                    break
                mapping[reference.step_id] = target_id
                if target_id not in chain_deps:
                    chain_deps.append(target_id)
            if not references_ok:
                continue
            candidate["arguments"] = rewrite_reference_tokens(
                candidate["arguments"], mapping
            )
            candidate["chain_deps"] = chain_deps
            reference_viable.append(candidate)
        candidates = reference_viable
        valid_candidate_ids = {candidate["id"] for candidate in candidates}

        # Resolve dependencies; reject tasks depending on invalid/unknown ids.
        viable: List[Dict[str, Any]] = []
        for candidate in candidates:
            raw_dependencies = candidate["raw_depends_on"]
            if raw_dependencies is None:
                raw_dependencies = []
            if isinstance(raw_dependencies, (str, int)):
                raw_dependencies = [raw_dependencies]
            if not isinstance(raw_dependencies, list):
                errors.append(
                    f"Step {candidate['id']}: depends_on must be a list."
                )
                continue
            raw_dependencies = list(raw_dependencies)
            for chain_dep in candidate.get("chain_deps") or []:
                if chain_dep not in raw_dependencies:
                    raw_dependencies.append(chain_dep)

            resolved: List[str] = []
            dependency_ok = True
            for raw_dependency in raw_dependencies:
                target_id = None
                if isinstance(raw_dependency, int) and not isinstance(
                    raw_dependency, bool
                ):
                    target_id = index_map.get(raw_dependency)
                    # Also accept 1-based integer references.
                    if target_id is None and raw_dependency >= 1:
                        target_id = index_map.get(raw_dependency - 1)
                elif isinstance(raw_dependency, str):
                    target_id = id_map.get(raw_dependency)
                    if target_id is None and raw_dependency.isdigit():
                        numeric = int(raw_dependency)
                        target_id = index_map.get(numeric)
                        if target_id is None and numeric >= 1:
                            target_id = index_map.get(numeric - 1)
                if target_id is None or target_id not in valid_candidate_ids:
                    errors.append(
                        f"Step {candidate['id']}: unknown dependency "
                        f"{raw_dependency!r}."
                    )
                    dependency_ok = False
                    break
                if target_id != candidate["id"] and target_id not in resolved:
                    resolved.append(target_id)
            if dependency_ok:
                candidate["depends_on"] = resolved
                viable.append(candidate)

        # Iteratively drop tasks whose dependency was dropped.
        changed = True
        while changed:
            changed = False
            viable_ids = {candidate["id"] for candidate in viable}
            next_viable = []
            for candidate in viable:
                missing = [
                    dep
                    for dep in candidate["depends_on"]
                    if dep not in viable_ids
                ]
                if missing:
                    errors.append(
                        f"Step {candidate['id']}: dependency "
                        f"{missing[0]!r} was rejected."
                    )
                    changed = True
                else:
                    next_viable.append(candidate)
            viable = next_viable

        # Remove cycles (and anything downstream of a cycle).
        acyclic_ids = self._acyclic_ids(viable)
        for candidate in viable:
            if candidate["id"] not in acyclic_ids:
                errors.append(
                    f"Step {candidate['id']}: part of a dependency cycle."
                )
        viable = [
            candidate
            for candidate in viable
            if candidate["id"] in acyclic_ids
        ]

        # Enforce max steps and prune dependencies on truncated tasks.
        viable = viable[: self.max_steps]
        kept_ids = {candidate["id"] for candidate in viable}
        steps: List[PlanStep] = []
        for candidate in viable:
            steps.append(
                PlanStep(
                    id=candidate["id"],
                    tool=candidate["tool"],
                    arguments=candidate["arguments"],
                    description=candidate["description"],
                    optional=candidate["optional"],
                    depends_on=[
                        dep
                        for dep in candidate["depends_on"]
                        if dep in kept_ids
                    ],
                    max_retries=candidate["max_retries"],
                )
            )

        self.last_validation_errors = errors
        if errors:
            self.last_error = "; ".join(errors)

        if not steps:
            reason = "Model plan did not contain any valid executable task."
            if errors:
                reason += " Rejected: " + "; ".join(errors[:3])
            return self._empty_model_plan(reason)

        model_reasoning = str(data.get("reasoning") or "").strip()
        reasoning_parts = [
            model_reasoning or "Model proposed a validated task plan."
        ]
        if errors:
            reasoning_parts.append(
                "Dropped invalid proposal(s): " + "; ".join(errors[:3])
            )
        intent = str(data.get("intent") or default_intent).strip() or default_intent

        plan = ExecutionPlan(
            plan_id=f"plan_{uuid.uuid4().hex[:8]}",
            intent=intent,
            steps=steps,
            reasoning=" ".join(reasoning_parts),
            source="model",
        )
        self.last_plan = plan
        return plan

    @staticmethod
    def _parse_plan_payload(raw_plan: Any) -> Any:
        if isinstance(raw_plan, (dict, list)):
            return raw_plan
        if not isinstance(raw_plan, str) or not raw_plan.strip():
            return None
        text = raw_plan.strip()
        if text.startswith("```"):
            text = re.sub(r"^```[a-zA-Z0-9_-]*\s*", "", text)
            text = re.sub(r"\s*```$", "", text).strip()
        try:
            return json.loads(text)
        except Exception:
            pass
        for opener, closer in (("{", "}"), ("[", "]")):
            start = text.find(opener)
            end = text.rfind(closer)
            if start != -1 and end > start:
                try:
                    return json.loads(text[start : end + 1])
                except Exception:
                    continue
        return None

    @staticmethod
    def _resolve_plan_reference(
        token: str,
        *,
        id_map: Dict[str, str],
        index_map: Dict[int, str],
        valid_ids: set,
    ) -> Optional[str]:
        """Resolve a model-supplied reference target to a canonical step id."""
        if not isinstance(token, str):
            return None
        token = token.strip()
        if token in id_map and id_map[token] in valid_ids:
            return id_map[token]
        if token in valid_ids:
            return token
        numeric = None
        if token.isdigit():
            numeric = int(token)
        else:
            step_match = re.fullmatch(r"step_(\d+)", token)
            if step_match:
                numeric = int(step_match.group(1))
        if numeric is not None:
            # Prefer 1-based step positions (step_1 == first step) and fall
            # back to the raw zero-based model index.
            for index in (numeric - 1, numeric):
                target = index_map.get(index)
                if target in valid_ids:
                    return target
        return None

    @staticmethod
    def _acyclic_ids(candidates: List[Dict[str, Any]]) -> set:
        ids = {candidate["id"] for candidate in candidates}
        indegree = {candidate_id: 0 for candidate_id in ids}
        children: Dict[str, List[str]] = {candidate_id: [] for candidate_id in ids}
        for candidate in candidates:
            for dep in candidate["depends_on"]:
                if dep in ids and dep != candidate["id"]:
                    indegree[candidate["id"]] += 1
                    children[dep].append(candidate["id"])
        ready = [cid for cid, degree in indegree.items() if degree == 0]
        resolved: set = set()
        while ready:
            current = ready.pop()
            resolved.add(current)
            for child in children[current]:
                indegree[child] -= 1
                if indegree[child] == 0:
                    ready.append(child)
        return resolved

    def _empty_model_plan(self, reason: str) -> ExecutionPlan:
        plan = ExecutionPlan(
            plan_id=f"plan_{uuid.uuid4().hex[:8]}",
            intent="general",
            steps=[],
            reasoning=reason,
            source="empty",
        )
        self.last_plan = plan
        return plan

    # -- reflection --------------------------------------------------------
    def reflect(
        self,
        outcomes: List[StepOutcome],
        user_request: str = "",
    ) -> Reflection:
        """Decide whether the observed task outcomes are sufficient."""
        self.state = AgentPhase.REFLECTING
        if not outcomes:
            return Reflection(
                verdict="complete",
                reason="No tool steps were planned.",
            )

        successes = [item for item in outcomes if item.succeeded]
        failures = [item for item in outcomes if not item.succeeded]
        required_failures = [
            item for item in failures if not item.step.optional
        ]
        optional_failures = [item for item in failures if item.step.optional]

        if successes and not failures:
            return Reflection(
                verdict="complete",
                reason=f"All {len(successes)} tool step(s) succeeded.",
            )

        if not required_failures:
            return Reflection(
                verdict="complete",
                reason=(
                    "All required tool steps succeeded"
                    + (
                        f"; {len(optional_failures)} optional step(s) failed."
                        if optional_failures
                        else "."
                    )
                ),
            )

        if successes:
            return Reflection(
                verdict="complete",
                reason=(
                    f"{len(successes)} of {len(outcomes)} tool step(s) "
                    "succeeded; answering with partial results."
                ),
            )

        return Reflection(
            verdict="abort",
            reason="All planned tool steps failed.",
        )


# Backward-compatible type aliases from the earlier planner draft.
@dataclass
class Task:
    id: str
    description: str
    required_tools: List[str] = field(default_factory=list)
    dependents: List[str] = field(default_factory=list)
    completed: bool = False
    status: TaskStatus = TaskStatus.PENDING


class TaskDecomposer:
    """Thin facade exposing request decomposition helpers for callers/tests."""

    def __init__(
        self,
        planner: Optional[AgentPlanner] = None,
        *,
        user_id: Optional[Any] = None,
    ):
        self.planner = planner or AgentPlanner(user_id=user_id)

    @staticmethod
    def clauses(message: str) -> List[Tuple[str, bool]]:
        return split_request_clauses(message)

    def decompose(
        self,
        message: str,
        *,
        available_tools: Optional[Iterable[str]] = None,
        documents: Optional[List[Dict[str, Any]]] = None,
    ) -> ExecutionPlan:
        return self.planner.plan(
            message,
            available_tools=available_tools,
            documents=documents,
        )


Plan = ExecutionPlan

__all__ = [
    "AgentPhase",
    "AgentState",
    "AgentPlanner",
    "ExecutionPlan",
    "MAX_PLAN_STEPS",
    "MAX_STEP_RETRIES",
    "Plan",
    "PlanStep",
    "Reflection",
    "StepOutcome",
    "Task",
    "TaskDecomposer",
    "TaskStatus",
    "extract_arithmetic_expression",
    "extract_arithmetic_expressions",
    "split_request_clauses",
    "validate_tool_arguments",
]
