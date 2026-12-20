"""Tool Selection stage of the Agent Core.

Selects and ranks registered tools for a user request *before* the model is
exposed to tool schemas. The selection is deterministic, explainable, and
bounded by the same security policy as the rest of the agent:

* only tools registered in :mod:`app.tools.tool_registry` are considered,
* tools flagged ``requires_confirmation`` are never offered as autonomous
  tools; they are surfaced separately as ``gated`` candidates so the model may
  request one and the backend can run the confirmation flow,
* permissions outside the policy allowlist (read-only by default) are
  excluded,
* requests that explicitly ask to answer "without tools" select nothing.

The resulting :class:`ToolSelection` is consumed by the orchestrator and
:class:`AIFunctionCaller` to expose only the selected schemas to the model,
validate proposed calls dynamically, and refresh the exposed set after
observations in multi-step workflows.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from app.tools.tool_registry import TOOLS

DEFAULT_MAX_SELECTED_TOOLS = 4
DEFAULT_MIN_SCORE = 0.25
_USED_TOOL_PENALTY = 0.10

_FILENAME_RE = re.compile(
    r"[\w.\- ]+\.(?:txt|csv|md|json|log|pdf|docx)\b", re.IGNORECASE
)

_FILE_INTENT_RE = re.compile(
    r"\b(?:read|open|summari[sz]e|analy[sz]e|explain|contents?|inspect|"
    r"show\s+me|what(?:'s|\s+is)\s+in)\b",
    re.IGNORECASE,
)

_EXPLICIT_NO_TOOLS_RE = re.compile(
    r"\b(?:without|no|don't|do\s+not|never)\s+(?:using\s+|use\s+)?tools?\b|"
    r"\banswer\s+directly\b|\bjust\s+answer\b|\bno\s+tool\s+calls?\b|"
    r"\bdon't\s+call\s+(?:any\s+)?tools?\b",
    re.IGNORECASE,
)

# Curated keyword/pattern lexicons let the selector match natural-language
# requests without calling a model. Registered tools without an entry fall
# back to tokens derived from their name, description, and schema.
_TOOL_LEXICON: Dict[str, Dict[str, Tuple[str, ...]]] = {
    "calculator": {
        "keywords": (
            "calculate",
            "compute",
            "evaluate",
            "solve",
            "arithmetic",
            "math",
            "maths",
            "equation",
            "expression",
            "sum",
            "total",
            "percent",
            "percentage",
            "plus",
            "minus",
            "times",
            "multiplied",
            "multiply",
            "divide",
            "divided",
            "subtract",
            "addition",
            "product",
        ),
        "patterns": (
            # Avoid matching ISO dates/timestamps such as 2026-12-18 or
            # 12:21:51.517194+00:00: arithmetic minus must be whitespace
            # separated and matches may not be glued to clock punctuation.
            (
                r"(?<![\w.:])\d+\s*[+*/%]\s*\d+(?![\d:])"
                r"|\d+\s+-\s+\d+"
            ),
            r"\d\s*%\s*of\b",
            r"\b(?:multiply|divide|add|subtract)\b[^.!?]{0,20}\d",
        ),
    },
    "current_time": {
        "keywords": (
            "time",
            "date",
            "day",
            "today",
            "clock",
            "utc",
            "timezone",
        ),
        "patterns": (
            r"\bwhat\s+time\s+is\s+it\b",
            r"\bwhat(?:'s|\s+is)\s+the\s+(?:current\s+)?time\b",
            r"\bwhat(?:'s|\s+is)\s+(?:today'?s\s+)?date\b",
            r"\bcurrent\s+(?:time|date|day)\b",
            r"\bdate\s+today\b",
            r"\btime\s+now\b",
            r"\bwhat\s+day\s+is\s+(?:it|today)\b",
        ),
    },
    "file_read": {
        "keywords": (
            "file",
            "files",
            "document",
            "documents",
            "attachment",
            "attachments",
            "attached",
            "read",
            "open",
            "inspect",
            "contents",
            "content",
            "summarize",
            "summarise",
            "analyze",
            "analyse",
            "explain",
            "show me",
        ),
        "patterns": (
            r"[\w.\- ]+\.(?:txt|csv|md|json|log|pdf|docx)\b",
        ),
    },
    "calculation": {
        "keywords": (
            "python",
            "python code",
            "script",
            "code execution",
            "execute code",
            "run code",
            "safe python",
            "write code",
            "calculation tool",
        ),
        "patterns": (
            r"\b(?:run|execute|use)\b[^.!?]{0,30}\bcalculation(?:\s+tool)?\b",
            r"\b(?:run|execute)\b[^.!?]{0,20}\bpython\b",
        ),
    },
}

_STOPWORDS = {
    "the",
    "and",
    "for",
    "with",
    "that",
    "this",
    "from",
    "into",
    "your",
    "you",
    "are",
    "will",
    "can",
    "use",
    "using",
    "tool",
    "tools",
}


def _contains_phrase(text_lower: str, phrase: str) -> bool:
    if not phrase:
        return False
    pattern = r"(?<![a-z0-9])" + re.escape(phrase.lower()) + r"(?![a-z0-9])"
    return re.search(pattern, text_lower) is not None


def _matching_documents(
    text: str, documents: Optional[List[Dict[str, Any]]]
) -> List[Dict[str, Any]]:
    """Return attached documents referenced by ``text``."""
    if not documents or not isinstance(text, str):
        return []

    matches: List[Dict[str, Any]] = []
    seen: set = set()
    lowered = text.lower()

    def remember(document: Dict[str, Any]) -> None:
        key = (
            document.get("id"),
            document.get("stored_filename"),
            document.get("original_filename"),
        )
        if key not in seen:
            seen.add(key)
            matches.append(document)

    for document in documents:
        names = (
            document.get("original_filename") or "",
            document.get("stored_filename") or "",
        )
        if any(
            isinstance(name, str) and name and name.lower() in lowered
            for name in names
        ):
            remember(document)

    for match in _FILENAME_RE.finditer(text):
        target = match.group(0).strip().strip(".,;:")
        target_lower = target.lower()
        tail = target_lower.split()[-1] if target_lower.split() else target_lower
        for document in documents:
            original = str(document.get("original_filename") or "").strip()
            stored = str(document.get("stored_filename") or "").strip()
            original_lower = original.lower()
            stored_lower = stored.lower()
            stored_base = stored_lower.rsplit("/", 1)[-1]
            if (tail in {original_lower, stored_lower, stored_base}) or (
                original_lower and original_lower in target_lower
            ):
                remember(document)

    if len(documents) == 1 and _FILE_INTENT_RE.search(text):
        remember(documents[0])

    return matches


@dataclass
class ToolCandidate:
    """Scored view of one registered tool for a request."""

    name: str
    score: float = 0.0
    reasons: List[str] = field(default_factory=list)
    permission: str = "read"
    requires_confirmation: bool = False
    matched_arguments: Dict[str, Any] = field(default_factory=dict)
    eligible: bool = True
    excluded_reason: Optional[str] = None

    @property
    def reason(self) -> str:
        return "; ".join(self.reasons)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "score": self.score,
            "reason": self.reason,
            "reasons": list(self.reasons),
            "permission": self.permission,
            "requires_confirmation": self.requires_confirmation,
            "matched_arguments": dict(self.matched_arguments),
            "eligible": self.eligible,
            "excluded_reason": self.excluded_reason,
        }


@dataclass
class ToolSelectionContext:
    """Inputs the selector evaluates for one agent turn."""

    message: str = ""
    documents: List[Dict[str, Any]] = field(default_factory=list)
    has_prior_history: bool = False
    allowed_tools: Optional[List[str]] = None
    allowed_permissions: Tuple[str, ...] = ("read",)
    tool_autonomy_enabled: bool = True
    exclude_tools: List[str] = field(default_factory=list)
    used_tools: List[str] = field(default_factory=list)
    user_id: Optional[Any] = None
    allow_fallback_tools: Optional[bool] = None


@dataclass
class ToolSelection:
    """Result of tool selection for one request or tool-loop step."""

    selected: List[ToolCandidate] = field(default_factory=list)
    gated: List[ToolCandidate] = field(default_factory=list)
    excluded: List[ToolCandidate] = field(default_factory=list)
    scores: Dict[str, float] = field(default_factory=dict)
    source: str = "empty"  # relevance | gated_only | fallback | empty
    rationale: str = ""
    selection_id: str = ""

    @property
    def autonomous_tool_names(self) -> List[str]:
        return [candidate.name for candidate in self.selected]

    @property
    def gated_tool_names(self) -> List[str]:
        return [candidate.name for candidate in self.gated]

    @property
    def exposed_tool_names(self) -> List[str]:
        return list(
            dict.fromkeys(
                [*self.autonomous_tool_names, *self.gated_tool_names]
            )
        )

    @property
    def has_tools(self) -> bool:
        return bool(self.selected or self.gated)

    @property
    def signature(self) -> Tuple[Tuple[str, ...], Tuple[str, ...]]:
        """Stable identity used to detect meaningful selection changes."""
        return (
            tuple(self.autonomous_tool_names),
            tuple(self.gated_tool_names),
        )

    @staticmethod
    def _definition(name: str) -> Dict[str, Any]:
        tool = TOOLS.get(name) or {}
        return {
            "name": name,
            "description": tool.get("description", ""),
            "permission": tool.get("permission", "read"),
            "requires_confirmation": bool(
                tool.get("requires_confirmation", False)
            ),
            "input_schema": tool.get("input_schema", {}),
        }

    @property
    def autonomous_definitions(self) -> List[Dict[str, Any]]:
        return [self._definition(name) for name in self.autonomous_tool_names]

    @property
    def gated_definitions(self) -> List[Dict[str, Any]]:
        return [self._definition(name) for name in self.gated_tool_names]

    @property
    def prompt_note(self) -> str:
        parts = []
        if self.rationale:
            parts.append(self.rationale)
        if self.source == "fallback":
            parts.append(
                "No strong keyword match was found; all autonomously "
                "executable tools are exposed for dynamic selection."
            )
        return " ".join(parts)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "selection_id": self.selection_id,
            "source": self.source,
            "rationale": self.rationale,
            "selected": [candidate.to_dict() for candidate in self.selected],
            "gated": [candidate.to_dict() for candidate in self.gated],
            "excluded": [candidate.to_dict() for candidate in self.excluded],
            "selected_tools": self.autonomous_tool_names,
            "gated_tools": self.gated_tool_names,
            "exposed_tools": self.exposed_tool_names,
            "scores": dict(self.scores),
            "count": len(self.selected),
        }


def merge_tool_selections(
    previous: Optional[ToolSelection],
    refreshed: Optional[ToolSelection],
) -> Optional[ToolSelection]:
    """Combine a refreshed selection with tools already exposed this turn.

    Dynamic refresh may *add* tools that became relevant after an observation,
    but must not silently drop a tool that was relevant to the original
    request (e.g. the second step of a multi-tool chain). When the refresh
    falls back to exposing every autonomous tool, the previous focused
    selection is kept instead.
    """
    if previous is None:
        return refreshed
    if refreshed is None:
        return previous
    if refreshed.source == "empty":
        return previous

    if refreshed.source == "fallback" and previous.selected:
        gated_seen = {candidate.name for candidate in previous.gated}
        gated = list(previous.gated)
        for candidate in refreshed.gated:
            if candidate.name not in gated_seen:
                gated.append(candidate)
                gated_seen.add(candidate.name)
        return ToolSelection(
            selected=list(previous.selected),
            gated=gated,
            excluded=list(refreshed.excluded),
            scores=dict(previous.scores),
            source=previous.source,
            rationale=previous.rationale,
            selection_id=refreshed.selection_id,
        )

    refreshed_by_name: Dict[str, ToolCandidate] = {}
    for candidate in (
        *refreshed.selected,
        *refreshed.gated,
        *refreshed.excluded,
    ):
        refreshed_by_name.setdefault(candidate.name, candidate)

    # Keep already-exposed tools first (in their existing order) and append
    # newly relevant ones; this keeps prompts and refresh events stable when
    # a refresh only re-ranks tools that were already exposed.
    selected = []
    selected_names = set()
    for candidate in previous.selected:
        selected.append(refreshed_by_name.get(candidate.name, candidate))
        selected_names.add(candidate.name)
    for candidate in refreshed.selected:
        if candidate.name not in selected_names:
            selected.append(candidate)
            selected_names.add(candidate.name)

    gated = []
    gated_names = set()
    for candidate in previous.gated:
        if candidate.name in selected_names:
            continue
        gated.append(refreshed_by_name.get(candidate.name, candidate))
        gated_names.add(candidate.name)
    for candidate in refreshed.gated:
        if (
            candidate.name not in gated_names
            and candidate.name not in selected_names
        ):
            gated.append(candidate)
            gated_names.add(candidate.name)

    return ToolSelection(
        selected=selected,
        gated=gated,
        excluded=list(refreshed.excluded),
        scores=dict(refreshed.scores),
        source=refreshed.source or previous.source,
        rationale=refreshed.rationale or previous.rationale,
        selection_id=refreshed.selection_id,
    )


class ToolSelector:
    """Ranks and selects registered tools relevant to a request."""

    def __init__(
        self,
        *,
        max_tools: int = DEFAULT_MAX_SELECTED_TOOLS,
        min_score: float = DEFAULT_MIN_SCORE,
        allow_fallback_tools: bool = True,
        used_tool_penalty: float = _USED_TOOL_PENALTY,
    ):
        try:
            self.max_tools = max(1, int(max_tools))
        except (TypeError, ValueError):
            self.max_tools = DEFAULT_MAX_SELECTED_TOOLS
        try:
            self.min_score = float(min_score)
        except (TypeError, ValueError):
            self.min_score = DEFAULT_MIN_SCORE
        self.allow_fallback_tools = bool(allow_fallback_tools)
        self.used_tool_penalty = float(used_tool_penalty)

    @staticmethod
    def _lexicon(name: str, tool: Dict[str, Any]) -> Dict[str, Any]:
        if name in _TOOL_LEXICON:
            return _TOOL_LEXICON[name]
        words: List[str] = []
        text = f"{name.replace('_', ' ')} {tool.get('description', '')}"
        for word in re.findall(r"[a-z]{3,}", text.lower()):
            if word not in _STOPWORDS and word not in words:
                words.append(word)
        properties = (tool.get("input_schema") or {}).get("properties") or {}
        for key in properties:
            for word in re.findall(r"[a-z]{3,}", str(key).replace("_", " ").lower()):
                if word not in _STOPWORDS and word not in words:
                    words.append(word)
        return {"keywords": tuple(words), "patterns": ()}

    def _score_tool(
        self,
        name: str,
        tool: Dict[str, Any],
        context: ToolSelectionContext,
        text: str,
    ) -> Tuple[float, List[str], Dict[str, Any]]:
        reasons: List[str] = []
        hints: Dict[str, Any] = {}
        score = 0.0
        text_lower = text.lower()

        name_variants = {name.lower(), name.lower().replace("_", " ")}
        if any(
            _contains_phrase(text_lower, variant)
            for variant in name_variants
        ):
            score += 0.55
            reasons.append(f"request explicitly names '{name}'")

        lexicon = self._lexicon(name, tool)
        keyword_hits = [
            keyword
            for keyword in lexicon.get("keywords", ())
            if _contains_phrase(text_lower, keyword)
        ]
        if keyword_hits:
            multiword = sum(1 for keyword in keyword_hits if " " in keyword)
            score += min(0.54, 0.26 * len(keyword_hits) + 0.06 * multiword)
            reasons.append(
                "matched keyword(s): " + ", ".join(keyword_hits[:4])
            )

        pattern_hits = 0
        for pattern in lexicon.get("patterns", ()):
            try:
                if re.search(pattern, text, re.IGNORECASE):
                    pattern_hits += 1
            except re.error:  # pragma: no cover - defensive
                continue
        if pattern_hits:
            score += min(0.5, 0.32 * pattern_hits)
            reasons.append("matched request phrasing")

        schema = tool.get("input_schema") or {}
        properties = schema.get("properties") or {}

        # Argument-level evidence: usable values extracted from the request or
        # attached files let the selector prefer tools it can actually call.
        if "expression" in properties and name == "calculator":
            expressions: List[str] = []
            try:
                from app.agents.planner import extract_arithmetic_expressions

                expressions = extract_arithmetic_expressions(text)
            except Exception:  # pragma: no cover - defensive
                expressions = []
            if expressions:
                hints["expression"] = expressions[0]
                score += 0.42
                reasons.append(
                    f"extracted arithmetic expression '{expressions[0]}'"
                )

        if "file_path" in properties:
            matched_documents = _matching_documents(
                text, context.documents
            )
            if matched_documents:
                document = matched_documents[0]
                stored = str(
                    document.get("stored_filename") or ""
                ).strip()
                if stored:
                    owner = (
                        document.get("user_id")
                        if document.get("user_id") is not None
                        else context.user_id
                    )
                    path = f"{owner}/{stored}" if owner is not None else stored
                    hints["file_path"] = path
                    score += 0.38
                    reasons.append(
                        "matches attached document "
                        f"'{document.get('original_filename') or stored}'"
                    )
            elif context.documents and _FILE_INTENT_RE.search(text):
                score += 0.06
                reasons.append(
                    "documents are attached to the conversation"
                )

        if name in (context.used_tools or ()):
            score = max(0.0, score - self.used_tool_penalty)
            if score > 0:
                reasons.append("already used in this turn")

        return round(max(0.0, min(1.0, score)), 3), reasons, hints

    def select(self, context: ToolSelectionContext) -> ToolSelection:
        """Select autonomous and confirmation-gated tools for ``context``."""
        selection_id = f"sel_{uuid.uuid4().hex[:10]}"
        text = context.message if isinstance(context.message, str) else ""
        stripped = text.strip()

        if not stripped:
            return ToolSelection(
                source="empty",
                rationale="Empty request; no tools were selected.",
                selection_id=selection_id,
                scores={name: 0.0 for name in TOOLS},
            )

        if _EXPLICIT_NO_TOOLS_RE.search(stripped):
            return ToolSelection(
                source="empty",
                rationale=(
                    "The user explicitly asked for an answer without tools."
                ),
                selection_id=selection_id,
                scores={name: 0.0 for name in TOOLS},
            )

        if not context.tool_autonomy_enabled:
            return ToolSelection(
                source="empty",
                rationale="Autonomous tool use is disabled by policy.",
                selection_id=selection_id,
                scores={name: 0.0 for name in TOOLS},
            )

        allowed_autonomous = [
            name
            for name, tool in TOOLS.items()
            if tool.get("handler") is not None
            and not tool.get("requires_confirmation", False)
        ]
        if context.allowed_tools is not None:
            allowlist = set(context.allowed_tools)
            allowed_autonomous = [
                name for name in allowed_autonomous if name in allowlist
            ]
        allowed_permissions = set(
            context.allowed_permissions or ("read",)
        )
        excluded_names = {
            name
            for name in (context.exclude_tools or ())
            if isinstance(name, str)
        }

        order = {name: index for index, name in enumerate(TOOLS)}
        scores: Dict[str, float] = {}
        excluded_pool: List[ToolCandidate] = []
        eligible_autonomous: List[ToolCandidate] = []
        gated_pool: List[ToolCandidate] = []

        for name, tool in TOOLS.items():
            requires_confirmation = bool(
                tool.get("requires_confirmation", False)
            )
            permission = str(tool.get("permission", "read"))
            score, reasons, hints = self._score_tool(
                name, tool, context, stripped
            )
            scores[name] = score
            candidate = ToolCandidate(
                name=name,
                score=score,
                reasons=reasons,
                permission=permission,
                requires_confirmation=requires_confirmation,
                matched_arguments=hints,
            )

            if name in excluded_names:
                candidate.eligible = False
                candidate.excluded_reason = "excluded by selection context"
                excluded_pool.append(candidate)
                continue

            if requires_confirmation:
                if score >= self.min_score:
                    gated_pool.append(candidate)
                else:
                    candidate.eligible = False
                    candidate.excluded_reason = (
                        "confirmation-gated and not relevant to the request"
                    )
                    excluded_pool.append(candidate)
                continue

            if name not in allowed_autonomous:
                candidate.eligible = False
                if tool.get("handler") is None:
                    candidate.excluded_reason = (
                        "tool has no executable handler"
                    )
                elif permission not in allowed_permissions:
                    candidate.excluded_reason = (
                        f"permission '{permission}' is not allowed for "
                        "autonomous use"
                    )
                else:
                    candidate.excluded_reason = (
                        "not in the autonomous allowlist"
                    )
                excluded_pool.append(candidate)
                continue

            if permission not in allowed_permissions:
                candidate.eligible = False
                candidate.excluded_reason = (
                    f"permission '{permission}' is not allowed for "
                    "autonomous use"
                )
                excluded_pool.append(candidate)
                continue

            eligible_autonomous.append(candidate)

        selected = sorted(
            (
                candidate
                for candidate in eligible_autonomous
                if candidate.score >= self.min_score
            ),
            key=lambda candidate: (-candidate.score, order.get(candidate.name, 99)),
        )[: self.max_tools]
        gated = sorted(
            gated_pool,
            key=lambda candidate: (-candidate.score, order.get(candidate.name, 99)),
        )[: self.max_tools]

        selected_names = {candidate.name for candidate in selected}
        gated_names = {candidate.name for candidate in gated}
        for candidate in eligible_autonomous:
            if (
                candidate.name not in selected_names
                and candidate.name not in gated_names
            ):
                candidate.eligible = False
                candidate.excluded_reason = (
                    "below relevance threshold"
                    if candidate.score < self.min_score
                    else "not selected"
                )
                excluded_pool.append(candidate)

        if selected:
            source = "relevance"
            rationale = (
                f"Selected {len(selected)} tool(s) for the request: "
                + ", ".join(
                    f"{candidate.name} ({candidate.score:.2f})"
                    for candidate in selected
                )
                + "."
            )
        elif gated:
            source = "gated_only"
            rationale = (
                "Only confirmation-gated tool(s) matched the request: "
                + ", ".join(
                    f"{candidate.name} ({candidate.score:.2f})"
                    for candidate in gated
                )
                + ". They require explicit user approval before running."
            )
        else:
            fallback_allowed = (
                self.allow_fallback_tools
                if context.allow_fallback_tools is None
                else bool(context.allow_fallback_tools)
            )
            if fallback_allowed and eligible_autonomous:
                used = set(context.used_tools or ())
                ordered = sorted(
                    eligible_autonomous,
                    key=lambda candidate: (
                        candidate.name in used,
                        order.get(candidate.name, 99),
                    ),
                )[: self.max_tools]
                selected = [
                    ToolCandidate(
                        name=candidate.name,
                        score=candidate.score,
                        reasons=[
                            "fallback: no strong match; exposed for "
                            "dynamic model selection"
                        ],
                        permission=candidate.permission,
                        requires_confirmation=False,
                        matched_arguments=candidate.matched_arguments,
                        eligible=True,
                    )
                    for candidate in ordered
                ]
                selected_names = {
                    candidate.name for candidate in selected
                }
                source = "fallback"
                rationale = (
                    "No tool matched the request strongly; exposing all "
                    "autonomously executable tools for dynamic model "
                    "selection."
                )
            else:
                source = "empty"
                rationale = "No relevant tool was selected for this request."

        excluded = [
            candidate
            for candidate in excluded_pool
            if candidate.name not in selected_names
            and candidate.name not in gated_names
        ]
        excluded.sort(key=lambda candidate: order.get(candidate.name, 99))

        return ToolSelection(
            selected=selected,
            gated=gated,
            excluded=excluded,
            scores=scores,
            source=source,
            rationale=rationale,
            selection_id=selection_id,
        )


__all__ = [
    "DEFAULT_MAX_SELECTED_TOOLS",
    "DEFAULT_MIN_SCORE",
    "ToolCandidate",
    "ToolSelection",
    "ToolSelectionContext",
    "ToolSelector",
    "merge_tool_selections",
]
