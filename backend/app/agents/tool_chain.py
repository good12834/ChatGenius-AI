"""Multi-step tool chaining for the ChatGenius Agent Core.

Tools in a plan can feed the output of an earlier step into the arguments of a
later step using explicit output references::

    {{step_1.result.result}}        # scalar inside a tool's result dict
    {{step_1.result.content}}       # file_read content
    {{step_1.result.results.0.title}}
    {{step_1}}                      # whole result (when used as a full value)
    {{step_1.content}}              # shorthand for step_1.result.content

References are validated before planning completes, create implicit
``depends_on`` edges, and are resolved immediately before execution.  The
resolved arguments are what gets validated and passed to
:class:`ToolExecutionService` (so audit logs always show actual values).

Model-driven tool calls may use the same syntax with ``step_1``, ``step_2``,
… referring to earlier executed tool calls in the turn; ``last`` refers to the
most recently executed call.  Resolution is strict: referencing a failed or
missing step, or a missing field, fails the step without executing it.
"""

from __future__ import annotations

import copy
import json
import re
from dataclasses import dataclass, field, replace
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from app.agents.contracts import ExecutionPlan, PlanStep, StepOutcome

REFERENCE_PATTERN = re.compile(r"\{\{\s*([^{}]+?)\s*\}\}")
_FULL_REFERENCE_PATTERN = re.compile(r"^\s*\{\{\s*([^{}]+?)\s*\}\}\s*$")
_INNER_PATTERN = re.compile(
    r"^(?:steps\.)?([A-Za-z0-9_-]+)(.*)$"
)
_PATH_SEGMENT_PATTERN = re.compile(
    r"^(?:\.?([A-Za-z0-9_-]+)|\[(\d+)\])"
)

_METADATA_KEYS = {
    "result",
    "status",
    "success",
    "error",
    "summary",
    "tool",
    "tool_name",
    "arguments",
    "execution_id",
    "optional",
    "step_id",
}
_RESULT_INDEPENDENT_KEYS = {
    "status",
    "success",
    "error",
    "summary",
    "tool",
    "tool_name",
    "arguments",
    "execution_id",
    "optional",
    "step_id",
}


class ChainResolutionError(RuntimeError):
    """Raised when a tool-chain output reference cannot be resolved."""


@dataclass
class OutputReference:
    """A parsed ``{{step_id.path}}`` output reference."""

    step_id: str
    path: List[str] = field(default_factory=list)
    expression: str = ""
    raw: str = ""

    @property
    def display(self) -> str:
        suffix = "." + ".".join(self.path) if self.path else ""
        return f"{{{{{self.expression or (self.step_id + suffix)}}}}}"

    @property
    def path_text(self) -> str:
        return ".".join(self.path)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "step_id": self.step_id,
            "path": self.path_text,
            "expression": self.expression,
            "raw": self.raw,
        }


@dataclass
class ChainLink:
    """A data-flow edge from one step's output to another step's input."""

    from_step: str
    to_step: str
    path: str = ""
    reference: str = ""
    argument_path: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "type": "chain_link",
            "from_step": self.from_step,
            "to_step": self.to_step,
            "path": self.path,
            "reference": self.reference,
            "argument_path": self.argument_path,
        }


@dataclass
class ChainValidation:
    """Result of statically validating output references in a plan."""

    errors: List[str] = field(default_factory=list)
    links: List[ChainLink] = field(default_factory=list)

    @property
    def is_valid(self) -> bool:
        return not self.errors

    @property
    def chained_steps(self) -> int:
        return len({link.to_step for link in self.links})

    def to_dict(self) -> Dict[str, Any]:
        return {
            "valid": self.is_valid,
            "errors": list(self.errors),
            "links": [link.to_dict() for link in self.links],
            "chained_steps": self.chained_steps,
        }


@dataclass
class ChainResolution:
    """Resolved arguments plus metadata about references consumed."""

    arguments: Any
    references: List[OutputReference] = field(default_factory=list)
    resolved_references: List[Dict[str, Any]] = field(default_factory=list)

    @property
    def used(self) -> bool:
        return bool(self.references)


# ---------------------------------------------------------------------------
# Parsing and extraction
# ---------------------------------------------------------------------------
def _parse_path(rest: str) -> List[str]:
    parts: List[str] = []
    position = 0
    while position < len(rest):
        match = _PATH_SEGMENT_PATTERN.match(rest[position:])
        if not match:
            raise ChainResolutionError(
                f"Invalid reference path near {rest[position:]!r}."
            )
        token = match.group(1) if match.group(1) is not None else match.group(2)
        parts.append(token)
        position += match.end()
    return parts


def parse_reference_expression(expression: str) -> Optional[OutputReference]:
    """Parse the inside of a ``{{ ... }}`` reference."""

    if not isinstance(expression, str):
        return None
    inner = expression.strip()
    if not inner:
        return None
    match = _INNER_PATTERN.match(inner)
    if not match:
        return None
    step_id = match.group(1)
    rest = match.group(2) or ""
    try:
        path = _parse_path(rest)
    except ChainResolutionError:
        return None
    return OutputReference(
        step_id=step_id,
        path=path,
        expression=inner,
        raw="{{" + inner + "}}",
    )


def extract_references(value: Any) -> List[OutputReference]:
    """Return all distinct output references contained in ``value``."""

    references: List[OutputReference] = []
    seen: set = set()

    def visit(item: Any) -> None:
        if isinstance(item, str):
            for match in REFERENCE_PATTERN.finditer(item):
                reference = parse_reference_expression(match.group(1))
                if reference is None:
                    continue
                key = (reference.step_id, tuple(reference.path))
                if key in seen:
                    continue
                seen.add(key)
                references.append(reference)
        elif isinstance(item, Mapping):
            for key, nested in item.items():
                visit(key)
                visit(nested)
        elif isinstance(item, (list, tuple)):
            for nested in item:
                visit(nested)

    visit(value)
    return references


def extract_references_with_paths(
    value: Any,
    path: str = "",
) -> List[Tuple[OutputReference, str]]:
    """Return ``(reference, argument_path)`` pairs found inside ``value``."""

    found: List[Tuple[OutputReference, str]] = []

    def visit(item: Any, current_path: str) -> None:
        if isinstance(item, str):
            for match in REFERENCE_PATTERN.finditer(item):
                reference = parse_reference_expression(match.group(1))
                if reference is not None:
                    found.append((reference, current_path or "$"))
        elif isinstance(item, Mapping):
            for key, nested in item.items():
                child_path = (
                    f"{current_path}.{key}" if current_path else str(key)
                )
                visit(nested, child_path)
        elif isinstance(item, (list, tuple)):
            for index, nested in enumerate(item):
                visit(nested, f"{current_path}[{index}]")

    visit(value, path)
    return found


def is_reference_string(value: Any) -> bool:
    return isinstance(value, str) and bool(REFERENCE_PATTERN.search(value))


def find_malformed_references(value: Any) -> List[str]:
    """Return raw ``{{ ... }}`` tokens whose expression cannot be parsed."""

    malformed: List[str] = []

    def visit(item: Any) -> None:
        if isinstance(item, str):
            for match in REFERENCE_PATTERN.finditer(item):
                if parse_reference_expression(match.group(1)) is None:
                    malformed.append(match.group(0))
        elif isinstance(item, Mapping):
            for key, nested in item.items():
                visit(key)
                visit(nested)
        elif isinstance(item, (list, tuple)):
            for nested in item:
                visit(nested)

    visit(value)
    return malformed


def is_full_reference(value: Any) -> bool:
    return isinstance(value, str) and bool(_FULL_REFERENCE_PATTERN.match(value))


def contains_references(value: Any) -> bool:
    """True when ``value`` contains any reference-like ``{{ ... }}`` token.

    Malformed tokens count as references so resolution rejects them instead of
    passing template text through to a tool as a literal argument.
    """

    if isinstance(value, str):
        return bool(REFERENCE_PATTERN.search(value))
    if isinstance(value, Mapping):
        return any(
            contains_references(key) or contains_references(nested)
            for key, nested in value.items()
        )
    if isinstance(value, (list, tuple)):
        return any(contains_references(nested) for nested in value)
    return False


def sanitize_references_for_validation(
    value: Any,
    placeholder: str = "1",
) -> Any:
    """Replace references with placeholders for schema/semantic checks."""

    if isinstance(value, str):
        return REFERENCE_PATTERN.sub(placeholder, value)
    if isinstance(value, Mapping):
        return {
            key: sanitize_references_for_validation(item, placeholder)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [
            sanitize_references_for_validation(item, placeholder)
            for item in value
        ]
    if isinstance(value, tuple):
        return tuple(
            sanitize_references_for_validation(item, placeholder)
            for item in value
        )
    return value


def rewrite_reference_tokens(
    value: Any,
    mapping: Mapping[str, str],
) -> Any:
    """Rewrite step ids inside references using ``mapping``."""

    def rewrite_text(text: str) -> str:
        def replace(match: re.Match) -> str:
            raw_inner = match.group(1).strip()
            parsed = parse_reference_expression(raw_inner)
            if parsed is None:
                return match.group(0)
            replacement = mapping.get(parsed.step_id)
            if replacement is None:
                return match.group(0)
            suffix = "." + ".".join(parsed.path) if parsed.path else ""
            return "{{" + replacement + suffix + "}}"

        return REFERENCE_PATTERN.sub(replace, text)

    if isinstance(value, str):
        return rewrite_text(value)
    if isinstance(value, Mapping):
        return {
            key: rewrite_reference_tokens(item, mapping)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [rewrite_reference_tokens(item, mapping) for item in value]
    if isinstance(value, tuple):
        return tuple(rewrite_reference_tokens(item, mapping) for item in value)
    return value


def replace_reference_targets(
    value: Any,
    aliases: Mapping[str, str],
) -> Any:
    """Resolve alias tokens (such as ``last``) in references."""

    return rewrite_reference_tokens(value, aliases)


# ---------------------------------------------------------------------------
# Context building and resolution
# ---------------------------------------------------------------------------
def _summarize_result(result: Any, limit: int = 500) -> str:
    if result is None:
        return ""
    if isinstance(result, dict):
        for key in ("result", "utc_time", "content", "summary", "value"):
            if result.get(key) is not None:
                text = str(result[key])
                break
        else:
            try:
                text = json.dumps(result, default=str)
            except Exception:  # pragma: no cover - defensive
                text = str(result)
    elif isinstance(result, str):
        text = result
    else:
        text = str(result)
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) > limit:
        return text[: max(0, limit - 3)].rstrip() + "..."
    return text


def build_chain_context(
    items: Iterable[Any],
    *,
    aliases: Optional[Mapping[str, str]] = None,
) -> Dict[str, Any]:
    """Build a reference context from outcomes or tool-call records.

    Accepts :class:`StepOutcome` objects, dicts with step-like fields, or a
    mix.  Dict records without an explicit ``step_id`` are numbered in order
    as ``step_1``, ``step_2``, ….
    """

    context: Dict[str, Any] = {}
    counter = 0
    for item in items:
        if item is None:
            continue
        counter += 1
        if isinstance(item, StepOutcome):
            step_id = item.step.id
            entry = {
                "step_id": step_id,
                "tool": item.step.tool,
                "tool_name": item.step.tool,
                "status": item.status,
                "success": item.succeeded,
                "result": item.result,
                "error": item.error,
                "summary": _summarize_result(item.result)
                if item.succeeded
                else str(item.error or ""),
                "arguments": dict(
                    getattr(item, "resolved_arguments", None)
                    or item.step.arguments
                    or {}
                ),
                "execution_id": item.execution_id,
                "optional": bool(item.step.optional),
            }
        elif isinstance(item, Mapping):
            step_id = str(
                item.get("step_id")
                or item.get("id")
                or f"step_{counter}"
            )
            status = str(item.get("status") or "success")
            success = item.get("success")
            if success is None:
                success = status == "success"
            result = item.get("result")
            if result is None and "result_summary" in item and success:
                result = {"result": item.get("result_summary")}
            tool = str(
                item.get("tool") or item.get("tool_name") or item.get("name") or ""
            )
            entry = {
                "step_id": step_id,
                "tool": tool,
                "tool_name": tool,
                "status": status,
                "success": bool(success),
                "result": result,
                "error": item.get("error"),
                "summary": _summarize_result(result)
                if success
                else str(item.get("error") or ""),
                "arguments": dict(
                    item.get("arguments")
                    or item.get("resolved_arguments")
                    or {}
                ),
                "execution_id": item.get("execution_id"),
                "optional": bool(item.get("optional", False)),
            }
        else:
            continue
        context[step_id] = entry

    if aliases:
        for alias, target in aliases.items():
            if target in context:
                context[alias] = context[target]
    if context and "last" not in context:
        # ``last`` refers to the most recently executed step in this context.
        last_entry = None
        for value in context.values():
            last_entry = value
        if last_entry is not None:
            context["last"] = last_entry
    return context


def _canonical_step_id(
    token: str,
    context: Mapping[str, Any],
    aliases: Optional[Mapping[str, str]] = None,
) -> str:
    if token in context:
        return str(context[token].get("step_id") or token)
    if aliases and token in aliases and aliases[token] in context:
        return aliases[token]
    raise ChainResolutionError(
        f"Unknown or not-yet-executed step reference '{token}'."
    )


def _resolve_reference_value(
    reference: OutputReference,
    context: Mapping[str, Any],
    aliases: Optional[Mapping[str, str]] = None,
) -> Tuple[Any, str]:
    canonical = _canonical_step_id(reference.step_id, context, aliases)
    entry = context.get(reference.step_id) or context.get(canonical)
    if entry is None:  # pragma: no cover - defensive
        raise ChainResolutionError(
            f"Unknown or not-yet-executed step reference "
            f"'{reference.step_id}'."
        )

    path = list(reference.path)
    success = bool(entry.get("success", entry.get("status") == "success"))
    if path and path[0] in _METADATA_KEYS:
        if path[0] == "result" and not success:
            raise ChainResolutionError(
                f"Step {canonical} did not succeed; its output cannot be "
                "referenced."
            )
        current = entry.get(path[0])
        remaining = path[1:]
    else:
        if not success:
            raise ChainResolutionError(
                f"Step {canonical} did not succeed; its output cannot be "
                "referenced."
            )
        current = entry.get("result")
        remaining = path

    if not remaining and not path:
        if not entry.get("success", entry.get("status") == "success"):
            raise ChainResolutionError(
                f"Step {canonical} did not succeed; its output cannot be "
                "referenced."
            )
        current = entry.get("result")

    for segment in remaining:
        if isinstance(current, Mapping):
            if segment in current:
                current = current[segment]
                continue
            raise ChainResolutionError(
                f"Step {canonical} result has no field '{segment}' "
                f"(reference {reference.display})."
            )
        if isinstance(current, (list, tuple)):
            try:
                index = int(segment)
            except (TypeError, ValueError):
                raise ChainResolutionError(
                    f"Step {canonical} result is a list; '{segment}' is not "
                    f"an index (reference {reference.display})."
                )
            if index < -len(current) or index >= len(current):
                raise ChainResolutionError(
                    f"Step {canonical} result index {index} is out of range "
                    f"(reference {reference.display})."
                )
            current = current[index]
            continue
        if current is None:
            raise ChainResolutionError(
                f"Step {canonical} result is empty while resolving "
                f"{reference.display}."
            )
        raise ChainResolutionError(
            f"Cannot traverse into {type(current).__name__} at "
            f"'{segment}' (reference {reference.display})."
        )
    return copy.deepcopy(current), canonical


def _stringify_value(value: Any) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, (dict, list, tuple)):
        try:
            return json.dumps(value, ensure_ascii=False, default=str)
        except Exception:  # pragma: no cover - defensive
            return str(value)
    if value is None:
        return ""
    return str(value)


def resolve_arguments_with_metadata(
    value: Any,
    context: Mapping[str, Any],
    *,
    aliases: Optional[Mapping[str, str]] = None,
) -> ChainResolution:
    """Resolve references in ``value`` and report which steps were consumed."""

    references: List[OutputReference] = []
    resolved_meta: List[Dict[str, Any]] = []

    def resolve_text(text: str, argument_path: str) -> Any:
        for match in REFERENCE_PATTERN.finditer(text):
            if parse_reference_expression(match.group(1)) is None:
                raise ChainResolutionError(
                    f"Malformed output reference {match.group(0)!r}."
                )
        full = _FULL_REFERENCE_PATTERN.match(text)
        if full:
            reference = parse_reference_expression(full.group(1))
            if reference is not None:
                resolved, canonical = _resolve_reference_value(
                    reference, context, aliases
                )
                references.append(reference)
                resolved_meta.append(
                    {
                        "reference": reference.display,
                        "requested_step_id": reference.step_id,
                        "step_id": canonical,
                        "path": reference.path_text,
                        "argument_path": argument_path or "$",
                    }
                )
                return resolved

        def substitute(match: re.Match) -> str:
            reference = parse_reference_expression(match.group(1))
            if reference is None:
                return match.group(0)
            resolved, canonical = _resolve_reference_value(
                reference, context, aliases
            )
            references.append(reference)
            resolved_meta.append(
                {
                    "reference": reference.display,
                    "requested_step_id": reference.step_id,
                    "step_id": canonical,
                    "path": reference.path_text,
                    "argument_path": argument_path or "$",
                }
            )
            return _stringify_value(resolved)

        return REFERENCE_PATTERN.sub(substitute, text)

    def visit(item: Any, argument_path: str) -> Any:
        if isinstance(item, str):
            return resolve_text(item, argument_path)
        if isinstance(item, Mapping):
            return {
                key: visit(
                    nested,
                    f"{argument_path}.{key}" if argument_path else str(key),
                )
                for key, nested in item.items()
            }
        if isinstance(item, list):
            return [
                visit(
                    nested,
                    f"{argument_path}[{index}]",
                )
                for index, nested in enumerate(item)
            ]
        if isinstance(item, tuple):
            return tuple(
                visit(
                    nested,
                    f"{argument_path}[{index}]",
                )
                for index, nested in enumerate(item)
            )
        return item

    resolved_value = visit(value, "")
    return ChainResolution(
        arguments=resolved_value,
        references=references,
        resolved_references=resolved_meta,
    )


def resolve_arguments(
    value: Any,
    context: Mapping[str, Any],
    *,
    aliases: Optional[Mapping[str, str]] = None,
) -> Any:
    """Resolve all output references in ``value``."""

    return resolve_arguments_with_metadata(
        value, context, aliases=aliases
    ).arguments


# ---------------------------------------------------------------------------
# Plan-level chaining
# ---------------------------------------------------------------------------
def validate_chain_plan(
    plan: ExecutionPlan,
    *,
    step_ids: Optional[Sequence[str]] = None,
) -> ChainValidation:
    """Validate references and collect chain links for ``plan``."""

    errors: List[str] = []
    links: List[ChainLink] = []
    known_ids = (
        set(step_ids)
        if step_ids is not None
        else {step.id for step in plan.steps}
    )
    step_by_id = {step.id: step for step in plan.steps}

    for step in plan.steps:
        for token in find_malformed_references(step.arguments):
            errors.append(
                f"Step {step.id} contains a malformed output reference "
                f"{token!r}."
            )
        for reference, argument_path in extract_references_with_paths(
            step.arguments
        ):
            if reference.step_id == step.id:
                errors.append(
                    f"Step {step.id} cannot reference its own output "
                    f"({reference.display})."
                )
                continue
            if reference.step_id not in known_ids:
                errors.append(
                    f"Step {step.id} references unknown step "
                    f"'{reference.step_id}'."
                )
                continue
            link = ChainLink(
                from_step=reference.step_id,
                to_step=step.id,
                path=reference.path_text,
                reference=reference.display,
                argument_path=argument_path,
            )
            if link not in links:
                links.append(link)

    # Detect cycles in the combined dependency + chain-link graph.
    adjacency: Dict[str, List[str]] = {step_id: [] for step_id in known_ids}
    for step_id, step in step_by_id.items():
        for dependency in step.depends_on:
            if dependency in adjacency and dependency != step_id:
                adjacency[dependency].append(step_id)
    for link in links:
        if link.to_step in adjacency and link.from_step != link.to_step:
            adjacency[link.from_step].append(link.to_step)

    visiting: set = set()
    visited: set = set()
    cycle_found = False

    def has_cycle(node: str) -> bool:
        if node in visiting:
            return True
        if node in visited:
            return False
        visiting.add(node)
        for nxt in adjacency.get(node, []):
            if has_cycle(nxt):
                return True
        visiting.discard(node)
        visited.add(node)
        return False

    for step_id in adjacency:
        if step_id not in visited and has_cycle(step_id):
            cycle_found = True
            break
    if cycle_found:
        errors.append("Plan contains a dependency cycle through chain references.")

    return ChainValidation(errors=errors, links=links)


def apply_chain_dependencies(plan: ExecutionPlan) -> ExecutionPlan:
    """Return a copy of ``plan`` with implicit reference dependencies added."""

    if plan is None or not plan.steps:
        return plan
    known_ids = {step.id for step in plan.steps}
    changed = False
    new_steps: List[PlanStep] = []
    for step in plan.steps:
        extra: List[str] = []
        for reference in extract_references(step.arguments):
            if (
                reference.step_id in known_ids
                and reference.step_id != step.id
                and reference.step_id not in step.depends_on
                and reference.step_id not in extra
            ):
                extra.append(reference.step_id)
        if extra:
            changed = True
            new_steps.append(
                replace(step, depends_on=[*step.depends_on, *extra])
            )
        else:
            new_steps.append(step)
    if not changed:
        return plan
    return replace(plan, steps=new_steps)


def build_chain_links(plan: ExecutionPlan) -> List[ChainLink]:
    """Return chain links for ``plan`` (empty list if none)."""

    if plan is None or not plan.steps:
        return []
    return validate_chain_plan(plan).links


def build_chain_summary(
    chain_id: str,
    links: Iterable[ChainLink],
) -> Dict[str, Any]:
    """Build a JSON-safe summary of chain links and depth."""

    normalized: List[ChainLink] = []
    seen: set = set()
    for link in links:
        key = (link.from_step, link.to_step, link.path, link.argument_path)
        if key in seen:
            continue
        seen.add(key)
        normalized.append(link)

    to_steps = {link.to_step for link in normalized}
    involved = set(to_steps)
    for link in normalized:
        involved.add(link.from_step)

    # Longest link path length (in edges).
    depth_by_node: Dict[str, int] = {node: 0 for node in involved}
    for _ in range(max(1, len(involved))):
        changed = False
        for link in normalized:
            candidate = depth_by_node.get(link.from_step, 0) + 1
            if candidate > depth_by_node.get(link.to_step, 0):
                depth_by_node[link.to_step] = candidate
                changed = True
        if not changed:
            break
    depth = max(depth_by_node.values(), default=0)

    return {
        "chain_id": chain_id,
        "chained": bool(normalized),
        "link_count": len(normalized),
        "step_count": len(to_steps),
        "chained_steps": sorted(to_steps),
        "involved_steps": sorted(involved),
        "depth": depth,
        "links": [link.to_dict() for link in normalized],
    }


__all__ = [
    "ChainLink",
    "ChainResolution",
    "ChainResolutionError",
    "ChainValidation",
    "OutputReference",
    "REFERENCE_PATTERN",
    "apply_chain_dependencies",
    "build_chain_context",
    "build_chain_links",
    "build_chain_summary",
    "contains_references",
    "extract_references",
    "extract_references_with_paths",
    "find_malformed_references",
    "is_full_reference",
    "is_reference_string",
    "parse_reference_expression",
    "replace_reference_targets",
    "resolve_arguments",
    "resolve_arguments_with_metadata",
    "rewrite_reference_tokens",
    "sanitize_references_for_validation",
    "validate_chain_plan",
]
