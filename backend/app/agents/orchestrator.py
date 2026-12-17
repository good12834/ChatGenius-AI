"""Agent Core orchestrator.

Coordinates the agent lifecycle for a chat turn::

    prepare turn -> build memory/context -> plan -> execute tools ->
    observe results -> reflect -> generate answer -> persist -> emit events

Two execution strategies are supported:

1. **Deterministic plan** – the planner recognises calculation, date/time,
   or attached-file requests and builds validated tool steps executed by the
   :class:`PlanExecutor`. Results are fed to the answer generator.
2. **Model-driven tools** – when no deterministic plan matches, the model
   decides through :class:`AIFunctionCaller` using the same secure registry.
   Web/research routes delegate directly to the intelligence router.

All tool executions are audited and rate-limited by the existing
:class:`ToolExecutionService`; the registry remains the security authority.
"""

from __future__ import annotations

import logging
import re
import time
from typing import Any, Dict, Iterator, List, Optional, Tuple

from app.agents.contracts import AgentPhase, ExecutionPlan, Reflection, StepOutcome
from app.agents.decision_engine import (
    AutonomousDecisionEngine,
    AutonomyPolicy,
    Decision,
    DecisionContext,
    DecisionStrategy,
    OutcomeReview,
)
from app.agents.executor import PlanExecutor
from app.agents.memory import build_agent_context, format_tool_results
from app.agents.planner import AgentPlanner
from app.agents.provider_runtime import ProviderRuntime, RouteDecision
from app.services.ai_function_calling import (
    AIFunctionCaller,
    build_tool_system_prompt,
)
from app.services.conversation_service import ConversationService
from app.services.response_service import ResponseService

logger = logging.getLogger(__name__)

AgentEvent = Tuple[str, Dict[str, Any]]
EmitFn = Any  # Callable[[str, Dict[str, Any]], None]


def _chunk_answer(answer: str) -> List[str]:
    return re.findall(r"\S+\s*", answer) or [answer]


class AgentOrchestrator:
    """Runs one agent turn using the configured tools and AI provider."""

    def __init__(
        self,
        *,
        runtime: Optional[ProviderRuntime] = None,
        planner: Optional[AgentPlanner] = None,
        executor: Optional[PlanExecutor] = None,
        decision_engine: Optional[AutonomousDecisionEngine] = None,
        max_tool_steps: Optional[int] = None,
        use_model_planner: bool = False,
    ):
        self.runtime = runtime or ProviderRuntime()
        self.planner = planner
        self.use_model_planner = use_model_planner
        if decision_engine is not None:
            self.decision_engine = decision_engine
            policy = decision_engine.policy
        else:
            policy = AutonomyPolicy()
            try:
                from flask import current_app, has_app_context

                if has_app_context():
                    policy = AutonomyPolicy.from_config(current_app.config)
            except Exception:  # pragma: no cover - defensive
                pass
            self.decision_engine = AutonomousDecisionEngine(policy)

        effective_max_steps = (
            max_tool_steps
            if max_tool_steps is not None
            else policy.max_tool_steps
        )
        self.max_tool_steps = effective_max_steps
        self.executor = executor or PlanExecutor(
            max_steps=effective_max_steps
        )

    # ------------------------------------------------------------------
    # Public entry points
    # ------------------------------------------------------------------
    def run(
        self,
        *,
        user,
        conversation_id: int,
        message: str,
        requested_model: str = "agent",
        file_ids: Optional[List[int]] = None,
        user_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Execute a complete agent turn and return the formatted payload."""
        payload, _events = self._execute_turn(
            user=user,
            conversation_id=conversation_id,
            message=message,
            requested_model=requested_model,
            file_ids=file_ids,
        )
        if not payload.get("success"):
            raise RuntimeError(
                payload.get("message")
                or "The AI provider could not produce an agent answer."
            )
        return payload

    def stream(
        self,
        *,
        user,
        conversation_id: int,
        message: str,
        requested_model: str = "agent",
        file_ids: Optional[List[int]] = None,
        user_id: Optional[int] = None,
    ) -> Iterator[AgentEvent]:
        """Execute an agent turn and yield ``(event_name, payload)`` tuples."""
        _payload, events = self._execute_turn(
            user=user,
            conversation_id=conversation_id,
            message=message,
            requested_model=requested_model,
            file_ids=file_ids,
        )
        return iter(events)

    # ------------------------------------------------------------------
    # Turn execution
    # ------------------------------------------------------------------
    def _execute_turn(
        self,
        *,
        user,
        conversation_id: int,
        message: str,
        requested_model: str,
        file_ids: Optional[List[int]],
    ) -> Tuple[Dict[str, Any], List[AgentEvent]]:
        started = time.perf_counter()
        turn = ConversationService.prepare(
            user, conversation_id, message, file_ids
        )
        conversation = turn["conversation"]

        agent_context = build_agent_context(
            user_id=user.id,
            conversation=conversation,
            history=turn["history"],
            document_context=turn["document_context"] or "",
        )

        route = self.runtime.resolve_route(message, requested_model)
        planner = self.planner or AgentPlanner(
            user_id=user.id,
            conversation_id=conversation.id,
            max_steps=self.max_tool_steps,
        )

        events: List[AgentEvent] = []

        def emit(name: str, payload: Dict[str, Any]) -> None:
            events.append((name, payload))

        emit(
            "start",
            {
                "success": True,
                "user_message": turn["user_message"].to_dict(),
                "provider": route.provider,
                "model": route.model_name,
                "mode": route.mode,
                "intent": route.classification.get("intent"),
                "agent_mode": True,
            },
        )

        available_tools = planner.available_tool_names()
        plan = planner.plan(
            message,
            available_tools=available_tools,
            documents=agent_context.documents,
        )

        has_prior_history = bool(
            len(turn["history"]) > 1
            or any(
                getattr(item, "role", None) == "assistant"
                for item in turn["history"]
            )
        )
        decision_context = DecisionContext(
            message=message,
            route=route,
            plan=plan,
            available_tools=list(available_tools),
            documents=list(agent_context.documents or []),
            has_prior_history=has_prior_history,
            memory_enabled=bool(
                getattr(conversation, "memory_enabled", True)
            ),
            use_model_planner=bool(self.use_model_planner),
        )
        decision = self.decision_engine.decide(decision_context)

        if decision.strategy == DecisionStrategy.MODEL_PLAN:
            plan = self._plan_with_model(
                planner,
                message=message,
                route=route,
                available_tools=available_tools,
                documents=agent_context.documents,
                context_text=agent_context.context_text,
            )
            if plan.is_empty:
                decision = self.decision_engine.decide(
                    decision_context,
                    exclude=[DecisionStrategy.MODEL_PLAN],
                )
                decision.metadata["model_plan_attempted"] = True
                decision.metadata["model_plan_reason"] = plan.reasoning
            else:
                decision.rationale = (
                    "Model-assisted planner produced a validated plan with "
                    f"{plan.task_count} task(s)."
                )
                decision.metadata["plan_source"] = "model"
                decision.metadata["planned_task_count"] = plan.task_count
                decision.signals = list(
                    dict.fromkeys(
                        [*decision.signals, "model_plan_validated"]
                    )
                )

        emit("decision", decision.to_dict())
        emit(
            "plan",
            {
                "plan": plan.to_dict(),
                "intent": plan.intent,
                "reasoning": plan.reasoning,
                "source": plan.source,
                "step_count": len(plan.steps),
                "task_count": plan.task_count,
                "dependency_map": plan.dependency_map(),
            },
        )

        tool_calls: List[Dict[str, Any]] = []
        reflection: Optional[Reflection] = None
        outcome_review: Optional[OutcomeReview] = None
        result: Dict[str, Any] = {}
        provider = route.provider
        model_name = route.model_name
        sources: List[Any] = []
        classification: Dict[str, Any] = route.classification

        if not plan.is_empty and decision.strategy in (
            DecisionStrategy.DETERMINISTIC_PLAN,
            DecisionStrategy.MODEL_PLAN,
        ):
            outcomes: List[StepOutcome] = self.executor.execute(
                plan,
                user_id=user.id,
                conversation_id=conversation.id,
                emit=emit,
            )
            reflection = planner.reflect(outcomes, message)
            emit("reflection", reflection.to_dict())
            outcome_review = self.decision_engine.review_outcomes(
                decision_context,
                decision,
                outcomes,
                reflection,
            )
            emit("outcome_decision", outcome_review.to_dict())
            tool_calls = [outcome.to_tool_call() for outcome in outcomes]

            tool_results = format_tool_results(outcomes)
            if tool_results:
                answer_prompt = (
                    f"{message}\n\n<tool_results>\n{tool_results}\n"
                    "</tool_results>\nUse the tool results above to answer "
                    "the user. Do not describe internal tool syntax."
                )
            elif reflection.verdict == "abort":
                answer_prompt = (
                    f"{message}\n\n(The planned tool steps could not be "
                    "completed. Answer directly as best you can and briefly "
                    "note the limitation.)"
                )
            else:
                answer_prompt = message

            result = self.runtime.generate_answer(
                answer_prompt,
                mode=route.mode,
                context=agent_context.context_text or None,
                model_override=route.model_override,
            )
            answer = (result.get("answer") or "").strip()
            if not answer:
                raise RuntimeError("The AI provider returned an empty answer.")

            provider = result.get("provider") or provider
            model_name = result.get("model") or model_name or route.model_name
            sources = result.get("sources") or []
            classification = (
                result.get("classification") or classification
            )
            for chunk in _chunk_answer(answer):
                emit("token", {"content": chunk})
        else:
            if decision.strategy == DecisionStrategy.CLARIFY:
                reflection = Reflection(
                    verdict="complete",
                    reason="The request needs clarification before tool use.",
                )
                answer = decision.clarification_question or (
                    "Could you clarify what you'd like me to do?"
                )
                for chunk in _chunk_answer(answer):
                    emit("token", {"content": chunk})
            else:
                reflection = Reflection(
                    verdict="complete",
                    reason=(
                        f"Decision '{decision.strategy.value}': "
                        f"{decision.rationale}"
                    ),
                )

            if decision.strategy == DecisionStrategy.CLARIFY:
                pass
            elif decision.strategy in (
                DecisionStrategy.WEB_SEARCH,
                DecisionStrategy.RESEARCH,
                DecisionStrategy.DIRECT_ANSWER,
            ):
                result = self.runtime.generate_answer(
                    message,
                    mode=route.mode,
                    context=agent_context.context_text or None,
                    model_override=route.model_override,
                )
                answer = (result.get("answer") or "").strip()
                if not answer:
                    raise RuntimeError(
                        "The AI provider returned an empty answer."
                    )
                provider = result.get("provider") or provider
                model_name = (
                    result.get("model") or model_name or route.model_name
                )
                sources = result.get("sources") or []
                classification = (
                    result.get("classification") or classification
                )
                for chunk in _chunk_answer(answer):
                    emit("token", {"content": chunk})
            else:
                system_prompt = build_tool_system_prompt()
                base_messages = list(agent_context.messages or [])
                if base_messages and base_messages[0].get("role") == "system":
                    combined_system = (
                        system_prompt
                        + "\n\n"
                        + base_messages[0].get("content", "")
                    )
                    function_messages = [
                        {"role": "system", "content": combined_system},
                        *base_messages[1:],
                    ]
                else:
                    function_messages = [
                        {"role": "system", "content": system_prompt},
                        *base_messages,
                    ]
                if not any(
                    item.get("role") == "user"
                    and item.get("content") == message
                    for item in function_messages[1:]
                ):
                    function_messages.append(
                        {"role": "user", "content": message}
                    )

                pending_events: List[AgentEvent] = []

                def emit_call(name: str, payload: Dict[str, Any]) -> None:
                    pending_events.append((name, payload))

                caller = AIFunctionCaller(
                    generate_fn=lambda msgs, mdl: self.runtime.generate_messages(
                        msgs, provider=route.provider, model=mdl
                    ),
                    stream_fn=lambda msgs, mdl: self.runtime.stream_messages(
                        msgs, provider=route.provider, model=mdl
                    ),
                    max_steps=self.max_tool_steps,
                )
                call_result = caller.run(
                    messages=function_messages,
                    model=route.model_name,
                    user_id=user.id,
                    conversation_id=conversation.id,
                    emit=emit_call,
                )

                for name, payload in pending_events:
                    emit(name, payload)

                if not call_result.get("success"):
                    elapsed_ms = int(
                        (time.perf_counter() - started) * 1000
                    )
                    ConversationService.log_failure(
                        user.id,
                        conversation.id,
                        route.provider,
                        elapsed_ms,
                    )
                    error_message = call_result.get("message") or (
                        "Tool use could not produce an answer."
                    )
                    if not any(name == "error" for name, _ in events):
                        emit(
                            "error",
                            {"success": False, "message": error_message},
                        )
                    return (
                        {
                            "success": False,
                            "message": error_message,
                            "conversation_id": conversation.id,
                            "agent_mode": True,
                        },
                        events,
                    )

                answer = (call_result.get("answer") or "").strip()
                if not answer:
                    elapsed_ms = int(
                        (time.perf_counter() - started) * 1000
                    )
                    ConversationService.log_failure(
                        user.id,
                        conversation.id,
                        route.provider,
                        elapsed_ms,
                    )
                    error_message = (
                        "The AI provider returned an empty answer."
                    )
                    emit(
                        "error",
                        {"success": False, "message": error_message},
                    )
                    return (
                        {
                            "success": False,
                            "message": error_message,
                            "conversation_id": conversation.id,
                            "agent_mode": True,
                        },
                        events,
                    )

                provider = call_result.get("provider") or provider
                model_name = (
                    call_result.get("model") or model_name or route.model_name
                )
                tool_calls = call_result.get("tool_calls") or []
                sources = []

        elapsed_ms = int((time.perf_counter() - started) * 1000)

        assistant_message = ConversationService.save_assistant(
            conversation=turn["conversation"],
            answer=answer,
            provider=provider,
            model_name=model_name,
            elapsed_ms=elapsed_ms,
            tool_calls=tool_calls or None,
        )

        result_payload = {
            "provider": provider,
            "model": model_name,
            "answer": answer,
            "grounded": bool(result.get("grounded", False)),
            "sources": sources,
            "classification": classification,
        }
        payload = ResponseService.format(
            result_payload,
            user_message=turn["user_message"],
            assistant_message=assistant_message,
            elapsed_ms=elapsed_ms,
            tools=[call.get("name") for call in tool_calls if call.get("name")],
            requested_model=requested_model,
        )
        payload["answer"] = answer
        payload["agent_mode"] = True
        payload["tool_calls"] = tool_calls
        payload["plan"] = plan.to_dict()
        payload["reflection"] = reflection.to_dict() if reflection else None
        payload["decision"] = decision.to_dict()
        payload["outcome_review"] = (
            outcome_review.to_dict() if outcome_review else None
        )
        if plan.steps:
            payload["intent"] = plan.intent
        elif plan.intent != "general":
            payload["intent"] = plan.intent

        emit(
            "done",
            {
                "success": True,
                "assistant_message": payload["assistant_message"],
                "provider": payload["provider"],
                "model": payload["model_name"],
                "intent": payload["intent"],
                "tools": payload["tools"],
                "tool_calls": tool_calls,
                "agent_mode": True,
                "plan": payload["plan"],
                "reflection": payload["reflection"],
                "decision": payload["decision"],
                "outcome_review": payload["outcome_review"],
                "sources": payload["sources"],
                "response_time_ms": elapsed_ms,
            },
        )
        return payload, events

    def _plan_with_model(
        self,
        planner: AgentPlanner,
        *,
        message: str,
        route: RouteDecision,
        available_tools: List[str],
        documents: List[Dict[str, Any]],
        context_text: str,
    ) -> ExecutionPlan:
        """Ask the active provider for a validated JSON task plan."""

        def generate(prompt: str) -> Any:
            return self.runtime.generate_messages(
                [
                    {
                        "role": "system",
                        "content": (
                            "You are an AI agent task planner. Return only "
                            "valid JSON matching the requested schema."
                        ),
                    },
                    {"role": "user", "content": prompt},
                ],
                provider=route.provider,
                model=route.model_name,
            )

        try:
            return planner.plan_with_model(
                message,
                generate,
                available_tools=available_tools,
                documents=documents,
                extra_context=context_text,
            )
        except Exception as exc:  # pragma: no cover - defensive
            logger.warning("Model-assisted planning failed: %s", exc)
            return ExecutionPlan(
                plan_id=f"plan_{int(time.time() * 1000)}",
                intent="general",
                steps=[],
                reasoning="Model-assisted planning failed; falling back.",
                source="empty",
            )


# Backward-compatible alias used by older imports.
AgentCore = AgentOrchestrator

__all__ = ["AgentCore", "AgentOrchestrator"]
