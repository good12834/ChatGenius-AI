"""Autonomous Decision Engine for the Agent Core.

The decision engine is the policy layer between request understanding and
execution. Given a request, the resolved provider route, the deterministic
plan, attached documents, and available tools, it chooses the safest and most
effective autonomous strategy:

* ``deterministic_plan`` – execute a validated, rule-based task plan.
* ``model_plan`` – ask the model for a JSON task plan (opt-in).
* ``web_search`` / ``research`` – delegate to the intelligence router.
* ``model_tools`` – let the model decide through the function-calling loop.
* ``direct_answer`` – answer without tools.
* ``clarify`` – ask the user a focused clarifying question (opt-in).

The engine also enforces autonomy boundaries (read-only autonomous tools,
human confirmation for gated tools), emits an explainable decision record
(scores, signals, risk, fallbacks, constraints), and reviews outcomes after
execution to decide how the turn should conclude.

Decisions are deterministic and rule-based so they are auditable and
independently testable. No model call is made by the decision engine itself.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from app.agents.contracts import ExecutionPlan, Reflection, StepOutcome


class DecisionStrategy(str, Enum):
    """Execution strategy chosen by the autonomous decision engine."""

    DETERMINISTIC_PLAN = "deterministic_plan"
    MODEL_PLAN = "model_plan"
    WEB_SEARCH = "web_search"
    RESEARCH = "research"
    MODEL_TOOLS = "model_tools"
    DIRECT_ANSWER = "direct_answer"
    CLARIFY = "clarify"


class RiskLevel(str, Enum):
    """Coarse risk classification of an autonomous decision."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class OutcomeAction(str, Enum):
    """Action recommended after observing tool outcomes."""

    ANSWER = "answer"
    ANSWER_WITH_LIMITATIONS = "answer_with_limitations"
    FALLBACK = "fallback"


@dataclass
class AutonomyPolicy:
    """Guardrails applied by the decision engine."""

    allowed_permissions: Tuple[str, ...] = ("read",)
    tool_autonomy_enabled: bool = True
    allow_model_planning: bool = True
    allow_web: bool = True
    allow_research: bool = True
    clarify_on_ambiguity: bool = False
    allow_fallback_after_failure: bool = False
    max_tool_steps: int = 5

    @classmethod
    def from_config(cls, config: Optional[Mapping[str, Any]]) -> "AutonomyPolicy":
        """Build a policy from application configuration values."""
        if not config:
            return cls()

        def read(key: str, default: Any) -> Any:
            try:
                return config.get(key, default)
            except Exception:
                return default

        def as_bool(key: str, default: bool) -> bool:
            value = read(key, default)
            if isinstance(value, bool):
                return value
            if isinstance(value, str):
                return value.strip().lower() in ("1", "true", "yes", "on")
            if value is None:
                return default
            return bool(value)

        def as_int(key: str, default: int) -> int:
            value = read(key, default)
            try:
                return max(1, min(10, int(value)))
            except (TypeError, ValueError):
                return default

        return cls(
            tool_autonomy_enabled=as_bool(
                "AGENT_TOOL_AUTONOMY_ENABLED", True
            ),
            allow_web=as_bool("AGENT_ALLOW_WEB", True),
            allow_research=as_bool("AGENT_ALLOW_RESEARCH", True),
            clarify_on_ambiguity=as_bool(
                "AGENT_CLARIFICATION_ENABLED", False
            ),
            allow_fallback_after_failure=as_bool(
                "AGENT_FALLBACK_AFTER_TOOL_FAILURE", False
            ),
            max_tool_steps=as_int("AGENT_MAX_TOOL_STEPS", 5),
        )


@dataclass
class DecisionContext:
    """Inputs the decision engine evaluates for one turn."""

    message: str
    route: Any
    plan: Optional[ExecutionPlan] = None
    available_tools: List[str] = field(default_factory=list)
    documents: List[Dict[str, Any]] = field(default_factory=list)
    has_prior_history: bool = False
    memory_enabled: bool = True
    use_model_planner: bool = False
    allow_clarification: Optional[bool] = None


@dataclass
class _Candidate:
    strategy: DecisionStrategy
    score: float
    reason: str
    signals: List[str] = field(default_factory=list)


@dataclass
class Decision:
    """Explainable record of the strategy chosen for a turn."""

    strategy: DecisionStrategy
    confidence: float
    rationale: str
    risk: RiskLevel
    requires_confirmation: bool = False
    fallbacks: List[DecisionStrategy] = field(default_factory=list)
    signals: List[str] = field(default_factory=list)
    scores: Dict[str, float] = field(default_factory=dict)
    constraints: Dict[str, Any] = field(default_factory=dict)
    metadata: Dict[str, Any] = field(default_factory=dict)
    clarification_question: Optional[str] = None
    decision_id: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "decision_id": self.decision_id,
            "strategy": self.strategy.value,
            "confidence": self.confidence,
            "rationale": self.rationale,
            "risk": self.risk.value,
            "requires_confirmation": self.requires_confirmation,
            "fallbacks": [strategy.value for strategy in self.fallbacks],
            "signals": list(self.signals),
            "scores": dict(self.scores),
            "constraints": dict(self.constraints),
            "metadata": dict(self.metadata),
            "clarification_question": self.clarification_question,
        }


@dataclass
class OutcomeReview:
    """Recommendation after observing execution outcomes."""

    action: OutcomeAction
    reason: str
    fallback_strategy: Optional[DecisionStrategy] = None
    successful_steps: int = 0
    failed_steps: int = 0
    skipped_steps: int = 0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "action": self.action.value,
            "reason": self.reason,
            "fallback_strategy": (
                self.fallback_strategy.value
                if self.fallback_strategy is not None
                else None
            ),
            "successful_steps": self.successful_steps,
            "failed_steps": self.failed_steps,
            "skipped_steps": self.skipped_steps,
        }


# ---------------------------------------------------------------------------
# Signal detection (rule-based, explainable)
# ---------------------------------------------------------------------------

_GREETING_RE = re.compile(
    r"^(?:hi|hello|hey|hiya|good\s+(?:morning|afternoon|evening)|"
    r"thanks|thank\s+you|bye|goodbye|who\s+are\s+you|how\s+are\s+you)"
    r"(?:\s+there)?[\s!.?]*$",
    re.IGNORECASE,
)

_EXPLICIT_NO_TOOLS_RE = re.compile(
    r"\b(?:without|no|don't|do\s+not|never)\s+(?:using\s+|use\s+)?tools?\b|"
    r"\banswer\s+directly\b|\bjust\s+answer\b|\bno\s+tool\s+calls?\b|"
    r"\bdon't\s+call\s+(?:any\s+)?tools?\b",
    re.IGNORECASE,
)

_TOOL_INTENT_RE = re.compile(
    r"\b(?:calculate|compute|evaluate|solve|math|arithmetic|percent|percentage|"
    r"multiply|multiplied|add|subtract|divide|plus|minus|times|"
    r"what\s+time|what(?:'s|\s+is)\s+the\s+(?:current\s+)?time|"
    r"what(?:'s|\s+is)\s+(?:today'?s\s+)?date|what\s+day|"
    r"read|open|summari[sz]e|analy[sz]e|inspect|contents?|"
    r"file|document|csv|json|pdf|tool|python|code|run|execute|convert|"
    r"search|look\s+up)\b",
    re.IGNORECASE,
)

_CONFIRMATION_PATTERNS = (
    re.compile(
        r"\b(?:run|execute|use)\b[^.!?]{0,40}"
        r"\b(?:python|code|calculation(?:\s+tool)?)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:safe\s+python|calculation\s+tool|write\s+code|"
        r"execute\s+code|run\s+code)\b",
        re.IGNORECASE,
    ),
)

_VAGUE_REFERENCE_RE = re.compile(
    r"\b(?:it|that|this|them|those|one|the\s+file|the\s+document|"
    r"the\s+result|that\s+file|that\s+document)\b",
    re.IGNORECASE,
)

_VAGUE_ACTION_RE = re.compile(
    r"^(?:do\s+it|do\s+that|go\s+ahead|continue|proceed|use\s+it|use\s+that|"
    r"convert\s+it|calculate\s+it|read\s+it|summari[sz]e\s+it|"
    r"what\s+about\s+that|same\s+thing)[\s!.?]*$",
    re.IGNORECASE,
)

_FILENAME_RE = re.compile(
    r"[\w\-. ]+\.(?:txt|csv|md|json|log|pdf|docx)\b", re.IGNORECASE
)


class AutonomousDecisionEngine:
    """Selects, explains, and reviews the autonomous strategy for a turn."""

    _PRIORITY = {
        DecisionStrategy.DETERMINISTIC_PLAN: 0,
        DecisionStrategy.MODEL_PLAN: 1,
        DecisionStrategy.RESEARCH: 2,
        DecisionStrategy.WEB_SEARCH: 3,
        DecisionStrategy.CLARIFY: 4,
        DecisionStrategy.MODEL_TOOLS: 5,
        DecisionStrategy.DIRECT_ANSWER: 6,
    }

    def __init__(self, policy: Optional[AutonomyPolicy] = None):
        self.policy = policy or AutonomyPolicy()

    # ------------------------------------------------------------------
    # Signals
    # ------------------------------------------------------------------
    @staticmethod
    def _confirmation_tool_names() -> List[str]:
        try:
            from app.tools.tool_registry import TOOLS

            return [
                name
                for name, tool in TOOLS.items()
                if tool.get("requires_confirmation", False)
            ]
        except Exception:  # pragma: no cover - defensive import guard
            return []

    def _detect_confirmation_intent(self, text: str) -> Tuple[bool, List[str]]:
        matched: List[str] = []
        for pattern in _CONFIRMATION_PATTERNS:
            if pattern.search(text):
                matched.append("confirmation_phrase")
                break
        for tool_name in self._confirmation_tool_names():
            if re.search(rf"\b{re.escape(tool_name)}\b", text, re.I):
                matched.append(f"tool:{tool_name}")
        return bool(matched), matched

    @staticmethod
    def _normalize_route(route: Any) -> Tuple[str, Dict[str, Any], Optional[str], Optional[str]]:
        if route is None:
            return "local", {}, None, None
        mode = str(getattr(route, "mode", "") or "").strip().lower()
        classification = getattr(route, "classification", {}) or {}
        if not isinstance(classification, dict):
            classification = {}
        provider = getattr(route, "provider", None)
        model_name = getattr(route, "model_name", None)
        return mode, classification, provider, model_name

    def _is_ambiguous(self, context: DecisionContext, text: str) -> bool:
        if context.plan is not None and not context.plan.is_empty:
            return False
        if context.documents or context.has_prior_history:
            return False
        stripped = text.strip()
        if not stripped:
            return True
        if _VAGUE_ACTION_RE.match(stripped):
            return True
        words = re.findall(r"[\w'-]+", stripped)
        if len(words) <= 5 and _VAGUE_REFERENCE_RE.search(stripped):
            if not re.search(r"\d", stripped) and not _FILENAME_RE.search(stripped):
                return True
        return False

    @staticmethod
    def _clarification_question(text: str) -> str:
        if re.search(r"\b(?:file|document|pdf|attachment)\b", text, re.I):
            return (
                "Which file would you like me to use? Please attach it or "
                "share its name."
            )
        if re.search(r"\b(?:calculate|compute|convert)\b", text, re.I):
            return "What values would you like me to use for that calculation?"
        return "Could you clarify what you'd like me to do?"

    # ------------------------------------------------------------------
    # Decision making
    # ------------------------------------------------------------------
    def decide(
        self,
        context: DecisionContext,
        *,
        exclude: Optional[Iterable[DecisionStrategy]] = None,
    ) -> Decision:
        """Choose the best autonomous strategy for ``context``."""
        excluded = {
            item
            if isinstance(item, DecisionStrategy)
            else DecisionStrategy(str(item))
            for item in (exclude or ())
        }
        text = context.message if isinstance(context.message, str) else ""
        stripped = text.strip()
        route_mode, classification, provider, model_name = self._normalize_route(
            context.route
        )
        plan = context.plan
        plan_steps = list(plan.steps) if plan is not None else []
        plan_nonempty = bool(plan_steps)
        available_tools = list(context.available_tools or [])
        documents = list(context.documents or [])

        greeting = bool(_GREETING_RE.match(stripped))
        explicit_no_tools = bool(_EXPLICIT_NO_TOOLS_RE.search(stripped))
        tool_intent = bool(_TOOL_INTENT_RE.search(stripped)) or plan_nonempty
        confirmation_needed, confirmation_matches = (
            self._detect_confirmation_intent(stripped)
        )
        ambiguous = self._is_ambiguous(context, text)
        clarify_enabled = (
            context.allow_clarification
            if context.allow_clarification is not None
            else self.policy.clarify_on_ambiguity
        )

        signals: List[str] = [
            f"route_mode:{route_mode or 'unknown'}",
            f"route_intent:{classification.get('intent')}",
            f"available_tools:{len(available_tools)}",
            f"documents:{len(documents)}",
        ]
        if plan_nonempty:
            signals.append(f"deterministic_plan:{len(plan_steps)}")
        if greeting:
            signals.append("greeting")
        if explicit_no_tools:
            signals.append("explicit_no_tools")
        if tool_intent:
            signals.append("tool_intent")
        if confirmation_needed:
            signals.append("confirmation_intent")
            signals.extend(
                f"confirmation:{item}" for item in confirmation_matches
            )
        if ambiguous:
            signals.append("ambiguous_reference")
        if context.has_prior_history:
            signals.append("prior_history")
        if context.use_model_planner:
            signals.append("model_planning_enabled")
        if not context.memory_enabled:
            signals.append("memory_disabled")

        candidates: List[_Candidate] = []

        def add(
            strategy: DecisionStrategy,
            score: float,
            reason: str,
            candidate_signals: Optional[Sequence[str]] = None,
        ) -> None:
            if strategy in excluded:
                return
            clamped = round(max(0.0, min(1.0, score)), 3)
            candidates.append(
                _Candidate(
                    strategy=strategy,
                    score=clamped,
                    reason=reason,
                    signals=list(candidate_signals or []),
                )
            )

        # Explicit "answer without tools" always wins and respects the user.
        if explicit_no_tools:
            return self._finalize(
                context=context,
                route_mode=route_mode,
                classification=classification,
                provider=provider,
                model_name=model_name,
                plan_steps=plan_steps,
                available_tools=available_tools,
                documents=documents,
                signals=signals,
                candidates=[
                    _Candidate(
                        strategy=DecisionStrategy.DIRECT_ANSWER,
                        score=0.95,
                        reason=(
                            "The user explicitly asked for an answer "
                            "without tools."
                        ),
                    )
                ],
                requires_confirmation=confirmation_needed,
                clarify_enabled=clarify_enabled,
                excluded=excluded,
            )

        # Deterministic plan wins when the planner has validated steps.
        if plan_nonempty and not explicit_no_tools:
            add(
                DecisionStrategy.DETERMINISTIC_PLAN,
                0.96 + min(0.03, 0.01 * len(plan_steps)),
                (
                    f"Planner produced {len(plan_steps)} validated task(s); "
                    "executing them deterministically is fastest and safest."
                ),
                ["plan_validated"],
            )

        # Provider/classification routes.
        if (
            route_mode == "research"
            or classification.get("research")
        ) and self.policy.allow_research:
            add(
                DecisionStrategy.RESEARCH,
                0.92,
                "The request calls for multi-source deep research.",
                ["route_research"],
            )

        if (
            route_mode == "web"
            or classification.get("web_search")
        ) and self.policy.allow_web:
            add(
                DecisionStrategy.WEB_SEARCH,
                0.9,
                "The request needs current or online information.",
                ["route_web"],
            )

        # Model-assisted JSON planning (opt-in) when deterministic planning
        # found nothing.
        if (
            not plan_nonempty
            and context.use_model_planner
            and self.policy.allow_model_planning
            and route_mode not in ("web", "research")
        ):
            add(
                DecisionStrategy.MODEL_PLAN,
                0.88,
                "No deterministic task matched; model-assisted planning is "
                "enabled.",
                ["model_planning_enabled"],
            )

        # Model-driven function calling.
        tool_autonomy = (
            self.policy.tool_autonomy_enabled
            and (available_tools or confirmation_needed)
        )
        if tool_autonomy:
            score = 0.55
            reasons: List[str] = []
            tool_signals: List[str] = []
            if tool_intent:
                score += 0.24
                reasons.append("request has tool intent")
                tool_signals.append("tool_intent")
            if confirmation_needed:
                score += 0.12
                reasons.append(
                    "request may need confirmation-gated tool handling"
                )
                tool_signals.append("confirmation_gated")
            if documents:
                score += 0.04
                reasons.append("documents are attached")
                tool_signals.append("documents_attached")
            if route_mode in ("local", "cloud"):
                score += 0.01
            if explicit_no_tools:
                score = 0.15
            add(
                DecisionStrategy.MODEL_TOOLS,
                score,
                (
                    "Let the model select from registered tools"
                    + (" (" + "; ".join(reasons) + ")." if reasons else ".")
                ),
                tool_signals,
            )

        # Direct answer without tools.
        direct_score = 0.5
        direct_signals: List[str] = []
        if greeting:
            direct_score += 0.38
            direct_signals.append("greeting")
        if explicit_no_tools:
            direct_score += 0.35
            direct_signals.append("explicit_no_tools")
        if not self.policy.tool_autonomy_enabled or not available_tools:
            direct_score += 0.15
            direct_signals.append("tools_unavailable")
        if not tool_intent:
            direct_score += 0.1
            direct_signals.append("no_tool_intent")
        if not plan_nonempty and route_mode not in ("web", "research"):
            direct_score += 0.03
        add(
            DecisionStrategy.DIRECT_ANSWER,
            direct_score,
            "Answer directly without invoking tools.",
            direct_signals,
        )

        # Clarification for genuinely ambiguous references (opt-in).
        if clarify_enabled and ambiguous and not plan_nonempty:
            add(
                DecisionStrategy.CLARIFY,
                0.93,
                "The request has an unresolved reference and no context to "
                "resolve it safely.",
                ["ambiguous_reference"],
            )

        if not candidates:
            # Every strategy was excluded; fall back to a direct answer
            # rather than leaving the turn undecided.
            candidates.append(
                _Candidate(
                    strategy=DecisionStrategy.DIRECT_ANSWER,
                    score=0.5,
                    reason=(
                        "All preferred strategies were excluded; answering "
                        "directly."
                    ),
                )
            )

        return self._finalize(
            context=context,
            route_mode=route_mode,
            classification=classification,
            provider=provider,
            model_name=model_name,
            plan_steps=plan_steps,
            available_tools=available_tools,
            documents=documents,
            signals=signals,
            candidates=candidates,
            requires_confirmation=confirmation_needed,
            clarify_enabled=clarify_enabled,
            excluded=excluded,
        )

    def _finalize(
        self,
        *,
        context: DecisionContext,
        route_mode: str,
        classification: Dict[str, Any],
        provider: Optional[str],
        model_name: Optional[str],
        plan_steps: List[Any],
        available_tools: List[str],
        documents: List[Dict[str, Any]],
        signals: List[str],
        candidates: List[_Candidate],
        requires_confirmation: bool,
        clarify_enabled: bool,
        excluded: set,
    ) -> Decision:
        ranked = sorted(
            candidates,
            key=lambda candidate: (
                -candidate.score,
                self._PRIORITY.get(candidate.strategy, 99),
            ),
        )
        top = ranked[0]
        second = ranked[1] if len(ranked) > 1 else None
        margin = top.score - (second.score if second is not None else 0.0)
        confidence = top.score
        if second is not None and margin < 0.08:
            confidence -= 0.08 - margin
        confidence = round(max(0.05, min(0.99, confidence)), 2)

        fallbacks: List[DecisionStrategy] = []
        for candidate in ranked[1:]:
            if candidate.strategy in excluded:
                continue
            if candidate.strategy not in fallbacks:
                fallbacks.append(candidate.strategy)
            if len(fallbacks) >= 3:
                break

        if requires_confirmation:
            risk = RiskLevel.HIGH
        elif top.strategy in (
            DecisionStrategy.MODEL_PLAN,
            DecisionStrategy.MODEL_TOOLS,
            DecisionStrategy.WEB_SEARCH,
            DecisionStrategy.RESEARCH,
        ) or any(
            signal.startswith("deterministic_plan:") for signal in signals
        ):
            risk = RiskLevel.MEDIUM
        else:
            risk = RiskLevel.LOW

        read_only = set(self.policy.allowed_permissions) <= {"read"}
        constraints = {
            "max_tool_steps": self.policy.max_tool_steps,
            "allowed_permissions": list(self.policy.allowed_permissions),
            "autonomous_tool_use": self.policy.tool_autonomy_enabled,
            "read_only_autonomy": read_only,
            "requires_confirmation": requires_confirmation,
            "allow_web": self.policy.allow_web,
            "allow_research": self.policy.allow_research,
            "allow_clarification": clarify_enabled,
        }
        metadata = {
            "mode": route_mode,
            "provider": provider,
            "model_name": model_name,
            "route_intent": classification.get("intent"),
            "route_confidence": classification.get("confidence"),
            "route_reason": classification.get("reason"),
            "plan_source": (
                getattr(context.plan, "source", "empty")
                if context.plan is not None
                else "empty"
            ),
            "planned_task_count": len(plan_steps),
            "available_tool_count": len(available_tools),
            "document_count": len(documents),
            "use_model_planner": bool(context.use_model_planner),
            "memory_enabled": bool(context.memory_enabled),
            "has_prior_history": bool(context.has_prior_history),
        }
        if context.use_model_planner:
            signals = [*signals, "model_planning_considered"]
        signals = [*signals, *top.signals]

        decision = Decision(
            strategy=top.strategy,
            confidence=confidence,
            rationale=top.reason,
            risk=risk,
            requires_confirmation=requires_confirmation,
            fallbacks=fallbacks,
            signals=list(dict.fromkeys(signals)),
            scores={
                candidate.strategy.value: candidate.score
                for candidate in sorted(
                    candidates,
                    key=lambda item: self._PRIORITY.get(item.strategy, 99),
                )
            },
            constraints=constraints,
            metadata=metadata,
            clarification_question=(
                self._clarification_question(context.message or "")
                if top.strategy == DecisionStrategy.CLARIFY
                else None
            ),
            decision_id=f"dec_{uuid.uuid4().hex[:10]}",
        )
        return decision

    def revise(
        self,
        context: DecisionContext,
        decision: Decision,
        *,
        exclude: Optional[Iterable[DecisionStrategy]] = None,
    ) -> Decision:
        """Pick the next-best strategy after ``decision`` failed or was used."""
        excluded = {decision.strategy}
        for item in exclude or ():
            excluded.add(
                item
                if isinstance(item, DecisionStrategy)
                else DecisionStrategy(str(item))
            )
        revised = self.decide(context, exclude=excluded)
        revised.metadata = {
            **revised.metadata,
            "previous_strategy": decision.strategy.value,
        }
        return revised

    # ------------------------------------------------------------------
    # Outcome review / feedback
    # ------------------------------------------------------------------
    def review_outcomes(
        self,
        context: DecisionContext,
        decision: Optional[Decision],
        outcomes: List[StepOutcome],
        reflection: Optional[Reflection] = None,
    ) -> OutcomeReview:
        """Review tool outcomes and recommend how to conclude the turn."""
        successful = sum(1 for outcome in outcomes if outcome.succeeded)
        failed = sum(
            1
            for outcome in outcomes
            if not outcome.succeeded and outcome.status == "failed"
        )
        skipped = sum(
            1 for outcome in outcomes if outcome.status == "skipped"
        )

        if not outcomes:
            return OutcomeReview(
                action=OutcomeAction.ANSWER,
                reason="No tool steps were executed.",
            )

        if successful == len(outcomes):
            return OutcomeReview(
                action=OutcomeAction.ANSWER,
                reason=f"All {successful} tool step(s) succeeded.",
                successful_steps=successful,
            )

        if successful > 0:
            return OutcomeReview(
                action=OutcomeAction.ANSWER_WITH_LIMITATIONS,
                reason=(
                    f"{successful} of {len(outcomes)} tool step(s) succeeded; "
                    "answering with partial results."
                ),
                successful_steps=successful,
                failed_steps=failed,
                skipped_steps=skipped,
            )

        # No step succeeded. Consider an autonomous fallback if configured.
        if (
            self.policy.allow_fallback_after_failure
            and decision is not None
        ):
            for fallback in decision.fallbacks:
                if fallback in (
                    DecisionStrategy.MODEL_TOOLS,
                    DecisionStrategy.DIRECT_ANSWER,
                    DecisionStrategy.WEB_SEARCH,
                    DecisionStrategy.RESEARCH,
                ):
                    return OutcomeReview(
                        action=OutcomeAction.FALLBACK,
                        reason=(
                            "All planned tool steps failed; switching to "
                            f"fallback strategy '{fallback.value}'."
                        ),
                        fallback_strategy=fallback,
                        successful_steps=0,
                        failed_steps=failed,
                        skipped_steps=skipped,
                    )

        reason = (
            reflection.reason
            if reflection is not None and reflection.reason
            else "All planned tool steps failed."
        )
        return OutcomeReview(
            action=OutcomeAction.ANSWER_WITH_LIMITATIONS,
            reason=reason,
            successful_steps=0,
            failed_steps=failed,
            skipped_steps=skipped,
        )


# Backward-friendly alias.
DecisionEngine = AutonomousDecisionEngine

__all__ = [
    "AutonomousDecisionEngine",
    "AutonomyPolicy",
    "Decision",
    "DecisionContext",
    "DecisionEngine",
    "DecisionStrategy",
    "OutcomeAction",
    "OutcomeReview",
    "RiskLevel",
]
