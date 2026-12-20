"""Observation stage for the ChatGenius Agent Core.

The executor produces :class:`StepOutcome` records containing raw tool
results.  The observation stage turns those records into compact, structured
:class:`Observation` objects that the reflection stage, replanner, and final
answer prompt can consume without re-interpreting arbitrary tool payloads.

Design goals:

* **deterministic and explainable** – no model call is required,
* **tool-shape tolerant** – calculator, date/time, file, search, and generic
  JSON results all produce a useful summary and facts,
* **safe for prompting** – summaries/facts are bounded in size,
* **failure aware** – errors are classified as retryable or permanent so
  reflection can recommend a retry/replan instead of blindly aborting.
"""

from __future__ import annotations

import json
import re
import uuid
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from app.agents.contracts import StepOutcome

_RETRYABLE_RE = re.compile(
    r"\b(?:timeout|timed\s*out|temporar(?:y|ily)|try\s+again|"
    r"rate[\s-]*limit|too\s+many\s+requests|429|502|503|504|"
    r"connection|network|unavailable|busy|overloaded|deadline|"
    r"service\s+unavailable|gateway\s+timeout)\b",
    re.IGNORECASE,
)

_PERMANENT_RE = re.compile(
    r"\b(?:not\s+found|does\s+not\s+exist|no\s+such\s+file|"
    r"invalid|permission\s+denied|unauthori[sz]ed|forbidden|"
    r"unsupported|not\s+allowed|required|missing\s+(?:argument|field)|"
    r"schema|validation|unknown\s+tool)\b",
    re.IGNORECASE,
)

_SUMMARY_KEYS = (
    "result",
    "utc_time",
    "time",
    "date",
    "answer",
    "content",
    "text",
    "summary",
    "message",
    "value",
)

_LIST_KEYS = ("rows", "items", "results", "data", "records", "matches")
_SOURCE_KEYS = ("sources", "citations", "references")


def _stringify(value: Any, limit: int = 500) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        text = value.strip()
    elif isinstance(value, (dict, list, tuple)):
        try:
            text = json.dumps(value, ensure_ascii=False, default=str)
        except Exception:  # pragma: no cover - defensive
            text = str(value)
    else:
        text = str(value).strip()
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) > limit:
        return text[: max(0, limit - 3)].rstrip() + "..."
    return text


def _safe_result(value: Any) -> Any:
    """Keep observation payloads JSON-friendly and bounded."""

    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, dict):
        result: Dict[str, Any] = {}
        for key, item in value.items():
            if isinstance(item, (dict, list, tuple)):
                text = _stringify(item, 2000)
                result[str(key)] = text
            elif isinstance(item, str) and len(item) > 2000:
                result[str(key)] = item[:1997] + "..."
            else:
                result[str(key)] = item
        return result
    if isinstance(value, (list, tuple)):
        items = list(value)
        safe = [
            _safe_result(item)
            if not isinstance(item, (dict, list, tuple))
            else _stringify(item, 500)
            for item in items[:20]
        ]
        if len(items) > 20:
            safe.append(f"... {len(items) - 20} more item(s)")
        return safe
    return _stringify(value, 2000)


def _extract_facts(
    result: Any,
    tool: str,
    *,
    limit: int = 5,
    fact_chars: int = 300,
) -> List[str]:
    facts: List[str] = []

    def add(value: Any) -> None:
        text = _stringify(value, fact_chars)
        if text and text not in facts:
            facts.append(text)

    if isinstance(result, dict):
        for key in _SUMMARY_KEYS:
            if key in result and result[key] is not None:
                add(result[key])
        for key in _LIST_KEYS:
            value = result.get(key)
            if isinstance(value, (list, tuple)):
                add(f"{len(value)} item(s) returned")
                for item in list(value)[:3]:
                    if isinstance(item, dict):
                        add(
                            item.get("title")
                            or item.get("name")
                            or item.get("url")
                            or item.get("source")
                            or _stringify(item, fact_chars)
                        )
                    elif isinstance(item, (list, tuple)):
                        add(_stringify(item, fact_chars))
                    else:
                        add(item)
        for key in _SOURCE_KEYS:
            value = result.get(key)
            if isinstance(value, (list, tuple)):
                for source in list(value)[:3]:
                    if isinstance(source, dict):
                        add(
                            source.get("title")
                            or source.get("url")
                            or source.get("source")
                            or _stringify(source, fact_chars)
                        )
                    else:
                        add(source)
    elif isinstance(result, (list, tuple)):
        add(f"{len(result)} item(s) returned")
        for item in list(result)[:3]:
            if not isinstance(item, (dict, list, tuple)):
                add(item)
    else:
        add(result)

    return facts[:limit]


def _summary(result: Any, limit: int = 500) -> str:
    if isinstance(result, dict):
        for key in _SUMMARY_KEYS:
            if key in result and result[key] is not None:
                return _stringify(result[key], limit)
        for key in _LIST_KEYS:
            value = result.get(key)
            if isinstance(value, (list, tuple)):
                return f"{len(value)} item(s) returned"
        return _stringify(result, limit)
    if isinstance(result, (list, tuple)):
        return f"{len(result)} item(s) returned"
    return _stringify(result, limit)


def is_retryable_error(error: Optional[str]) -> bool:
    """Whether an error message looks transient (timeout, 429, connection)."""
    if not error:
        return False
    if _PERMANENT_RE.search(error):
        return False
    return bool(_RETRYABLE_RE.search(error))


# Private alias kept for existing internal call sites.
_is_retryable = is_retryable_error


@dataclass
class Observation:
    """Structured interpretation of one tool execution outcome."""

    step_id: str
    tool: str
    status: str = "success"
    success: bool = True
    summary: str = ""
    result: Any = None
    facts: List[str] = field(default_factory=list)
    error: Optional[str] = None
    arguments: Dict[str, Any] = field(default_factory=dict)
    execution_id: Optional[int] = None
    duration_ms: int = 0
    optional: bool = False
    retryable: bool = False
    observation_id: str = ""
    metadata: Dict[str, Any] = field(default_factory=dict)

    @property
    def tool_name(self) -> str:
        return self.tool

    @property
    def result_summary(self) -> str:
        return self.summary

    @property
    def failed(self) -> bool:
        return self.status == "failed"

    @property
    def skipped(self) -> bool:
        return self.status == "skipped"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "observation_id": self.observation_id,
            "step_id": self.step_id,
            "tool": self.tool,
            "tool_name": self.tool,
            "status": self.status,
            "success": self.success,
            "summary": self.summary,
            "result": _safe_result(self.result),
            "facts": list(self.facts),
            "error": self.error,
            "arguments": dict(self.arguments),
            "execution_id": self.execution_id,
            "duration_ms": self.duration_ms,
            "optional": self.optional,
            "retryable": self.retryable,
            "metadata": dict(self.metadata),
        }

    @classmethod
    def from_outcome(cls, outcome: StepOutcome) -> "Observation":
        step = outcome.step
        success = outcome.succeeded
        if success:
            summary = _summary(outcome.result)
            facts = _extract_facts(outcome.result, step.tool)
            error = None
            retryable = False
        else:
            error = outcome.error or (
                "Skipped because a required step did not succeed."
                if outcome.status == "skipped"
                else "Tool execution failed."
            )
            summary = _stringify(error, 500)
            facts = []
            retryable = outcome.status == "failed" and _is_retryable(error)
        resolved = getattr(outcome, "resolved_arguments", None)
        arguments = (
            dict(resolved)
            if resolved is not None
            else dict(step.arguments or {})
        )
        metadata: Dict[str, Any] = {
            "step_description": step.description,
            "depends_on": list(step.depends_on),
        }
        chain = getattr(outcome, "chain", None)
        if chain:
            metadata["chain"] = dict(chain)
        if resolved is not None:
            metadata["template_arguments"] = dict(step.arguments or {})
        return cls(
            observation_id=f"obs_{uuid.uuid4().hex[:10]}",
            step_id=step.id,
            tool=step.tool,
            status=outcome.status,
            success=success,
            summary=summary,
            result=outcome.result,
            facts=facts,
            error=error,
            arguments=arguments,
            execution_id=outcome.execution_id,
            duration_ms=int(outcome.duration_ms or 0),
            optional=bool(step.optional),
            retryable=retryable,
            metadata=metadata,
        )

    @classmethod
    def from_tool_call(
        cls,
        tool_call: Dict[str, Any],
        *,
        index: int = 1,
    ) -> "Observation":
        tool = (
            tool_call.get("tool_name")
            or tool_call.get("name")
            or "unknown_tool"
        )
        status = str(tool_call.get("status") or "success")
        success = status == "success"
        summary = _stringify(
            tool_call.get("result_summary")
            or tool_call.get("summary")
            or tool_call.get("error")
            or (
                "Tool execution succeeded."
                if success
                else "Tool execution failed."
            ),
            500,
        )
        error = None if success else _stringify(
            tool_call.get("error") or summary, 500
        )
        result = tool_call.get("result")
        if result is None and success:
            result = {"result": tool_call.get("result_summary")}
        metadata: Dict[str, Any] = {}
        if tool_call.get("chain"):
            metadata["chain"] = dict(tool_call["chain"])
        if tool_call.get("template_arguments") is not None:
            metadata["template_arguments"] = dict(
                tool_call.get("template_arguments") or {}
            )
        return cls(
            observation_id=f"obs_{uuid.uuid4().hex[:10]}",
            step_id=str(tool_call.get("step_id") or f"call_{index}"),
            tool=str(tool),
            status=status,
            success=success,
            summary=summary,
            result=result,
            facts=_extract_facts(result, str(tool)) if success else [],
            error=error,
            arguments=dict(tool_call.get("arguments") or {}),
            execution_id=tool_call.get("execution_id"),
            optional=bool(tool_call.get("optional", False)),
            retryable=status == "failed" and _is_retryable(error),
            metadata=metadata,
        )


@dataclass
class ObservationBatch:
    """Collection helpers over observations from one iteration or turn."""

    observations: List[Observation] = field(default_factory=list)

    @property
    def count(self) -> int:
        return len(self.observations)

    def __len__(self) -> int:
        return len(self.observations)

    def __iter__(self):
        return iter(self.observations)

    @property
    def successes(self) -> List[Observation]:
        return [item for item in self.observations if item.success]

    @property
    def failures(self) -> List[Observation]:
        return [item for item in self.observations if item.failed]

    @property
    def skipped(self) -> List[Observation]:
        return [item for item in self.observations if item.skipped]

    @property
    def successful_tools(self) -> List[str]:
        return _unique(item.tool for item in self.successes)

    @property
    def failed_tools(self) -> List[str]:
        return _unique(
            item.tool
            for item in self.observations
            if item.failed or item.skipped
        )

    @property
    def tool_names(self) -> List[str]:
        return _unique(item.tool for item in self.observations)

    @property
    def all_succeeded(self) -> bool:
        return bool(self.observations) and all(
            item.success for item in self.observations
        )

    @property
    def has_failures(self) -> bool:
        return any(not item.success for item in self.observations)

    @property
    def has_required_failures(self) -> bool:
        return any(
            not item.success and not item.optional
            for item in self.observations
        )

    @property
    def retryable_tools(self) -> List[str]:
        return _unique(
            item.tool
            for item in self.observations
            if item.failed and item.retryable
        )

    @property
    def facts(self) -> List[str]:
        result: List[str] = []
        for item in self.observations:
            for fact in item.facts:
                if fact not in result:
                    result.append(fact)
        return result

    @property
    def errors(self) -> List[str]:
        return [
            item.error or item.summary
            for item in self.observations
            if not item.success
        ]

    @property
    def summaries(self) -> List[str]:
        return [item.summary for item in self.observations]

    def prompt_text(
        self,
        *,
        fact_limit: int = 12,
        char_limit: int = 4000,
    ) -> str:
        """Render observations for a model prompt."""

        if not self.observations:
            return ""
        lines: List[str] = []
        for item in self.observations:
            if item.success:
                lines.append(
                    f"[Observation: {item.tool}] {item.summary}"
                )
                for fact in item.facts[:3]:
                    if fact and fact not in item.summary:
                        lines.append(f"- {fact}")
            elif item.skipped:
                lines.append(
                    f"[Observation: {item.tool}] skipped: {item.summary}"
                )
            else:
                lines.append(
                    f"[Observation: {item.tool}] failed: {item.summary}"
                )
        text = "\n".join(lines)
        if len(text) > char_limit:
            text = text[: max(0, char_limit - 3)].rstrip() + "..."
        return text

    def to_dict(self) -> Dict[str, Any]:
        return {
            "count": self.count,
            "successes": len(self.successes),
            "failures": len(self.failures),
            "skipped": len(self.skipped),
            "successful_tools": self.successful_tools,
            "failed_tools": self.failed_tools,
            "tool_names": self.tool_names,
            "all_succeeded": self.all_succeeded,
            "has_failures": self.has_failures,
            "retryable_tools": self.retryable_tools,
            "facts": self.facts,
            "errors": self.errors,
            "observations": [
                observation.to_dict() for observation in self.observations
            ],
        }


# Backward/alternative naming used by integrations.
ObservationSet = ObservationBatch


def _unique(values: Iterable[Any]) -> List[Any]:
    result: List[Any] = []
    for value in values:
        if value not in result:
            result.append(value)
    return result


class ObservationEngine:
    """Builds structured observations from outcomes or model tool calls."""

    def __init__(
        self,
        *,
        max_facts: int = 5,
        summary_chars: int = 500,
    ):
        self.max_facts = max(1, int(max_facts))
        self.summary_chars = max(80, int(summary_chars))

    @classmethod
    def from_config(
        cls,
        config: Optional[Mapping[str, Any]] = None,
    ) -> "ObservationEngine":
        """Build an engine from Flask app config / environment settings."""

        def read(key: str, default: Any) -> Any:
            if not config:
                return default
            try:
                return config.get(key, default)
            except Exception:  # pragma: no cover - defensive mapping
                return default

        return cls(
            max_facts=int(read("AGENT_OBSERVATION_MAX_FACTS", 5) or 5),
            summary_chars=int(
                read("AGENT_OBSERVATION_SUMMARY_CHARS", 500) or 500
            ),
        )

    def observe_outcome(self, outcome: StepOutcome) -> Observation:
        observation = Observation.from_outcome(outcome)
        if observation.success:
            observation.summary = _summary(
                outcome.result, self.summary_chars
            )
            observation.facts = _extract_facts(
                outcome.result,
                outcome.step.tool,
                limit=self.max_facts,
            )
        return observation

    def observe(
        self,
        outcomes: Optional[
            Iterable[StepOutcome] | ObservationBatch | Sequence[Observation]
        ],
    ) -> ObservationBatch:
        if outcomes is None:
            return ObservationBatch()
        if isinstance(outcomes, ObservationBatch):
            return outcomes
        items = list(outcomes)
        if items and all(isinstance(item, Observation) for item in items):
            return ObservationBatch(list(items))
        return ObservationBatch(
            [
                self.observe_outcome(outcome)
                for outcome in items
                if isinstance(outcome, StepOutcome)
            ]
        )

    def from_tool_calls(
        self,
        tool_calls: Optional[Iterable[Dict[str, Any]]],
    ) -> ObservationBatch:
        return ObservationBatch(
            [
                Observation.from_tool_call(call, index=index)
                for index, call in enumerate(tool_calls or (), start=1)
                if isinstance(call, dict)
            ]
        )

    @staticmethod
    def merge(
        batches: Iterable[ObservationBatch],
    ) -> ObservationBatch:
        observations: List[Observation] = []
        for batch in batches:
            observations.extend(batch.observations)
        return ObservationBatch(observations)


# Alternative class names kept for discoverability.
Observer = ObservationEngine


def format_observations(
    batch: Optional[ObservationBatch],
    *,
    char_limit: int = 4000,
) -> str:
    if batch is None:
        return ""
    return batch.prompt_text(char_limit=char_limit)


__all__ = [
    "Observation",
    "ObservationBatch",
    "ObservationEngine",
    "ObservationSet",
    "Observer",
    "format_observations",
]
