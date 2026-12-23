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

import inspect
import logging
import re
import time
import uuid
from typing import Any, Dict, Iterator, List, Mapping, Optional, Tuple

from app.agents.contracts import AgentPhase, ExecutionPlan, Reflection, StepOutcome
from app.agents.decision_engine import (
    AutonomousDecisionEngine,
    AutonomyPolicy,
    Decision,
    DecisionContext,
    DecisionStrategy,
    OutcomeAction,
    OutcomeReview,
    RiskLevel,
)
from app.agents.execution_loop import (
    AgentExecutionLoop,
    ExecutionLoopConfig,
    ExecutionLoopResult,
    LoopStatus,
    ReplanRequest,
)
from app.agents.executor import PlanExecutor
from app.agents.memory import build_agent_context, format_tool_results
from app.agents.observation import ObservationEngine
from app.agents.planner import AgentPlanner
from app.agents.provider_runtime import ProviderRuntime, RouteDecision
from app.agents.reflection import (
    MODEL_REFLECTION_SYSTEM,
    ModelReflectionEngine,
    ReflectionConfig,
    ReflectionEngine,
)
from app.agents.task_persistence import (
    RECOVERABLE_TASK_STATUSES,
    TASK_AWAITING_ANSWER,
    TASK_CANCELLED,
    TASK_COMPLETED,
    TASK_FAILED,
    TASK_RUNNING,
    TaskPersistence,
    iteration_from_dict,
    outcome_from_dict,
    plan_from_dict,
    plan_to_dict,
    reflection_from_dict,
)
from app.agents.tool_chain import build_chain_links, build_chain_summary
from app.agents.tool_selector import ToolSelection, ToolSelectionContext, ToolSelector
from app.services.ai_function_calling import AIFunctionCaller
from app.services.conversation_service import ConversationService
from app.services.response_service import ResponseService

logger = logging.getLogger(__name__)

AgentEvent = Tuple[str, Dict[str, Any]]
EmitFn = Any  # Callable[[str, Dict[str, Any]], None]


def _chunk_answer(answer: str) -> List[str]:
    return re.findall(r"\S+\s*", answer) or [answer]


def _accepts_kwarg(func: Any, name: str) -> bool:
    try:
        params = inspect.signature(func).parameters
    except (TypeError, ValueError):
        return False
    if name in params:
        return True
    return any(
        param.kind == inspect.Parameter.VAR_KEYWORD
        for param in params.values()
    )


def _runtime_kwargs(func: Any, **candidates: Any) -> Dict[str, Any]:
    """Forward optional resilience kwargs only to runtimes that accept them."""
    return {
        key: value
        for key, value in candidates.items()
        if _accepts_kwarg(func, key)
    }


def _config_bool(value: Any, default: bool = True) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on")
    if value is None:
        return default
    return bool(value)


def _route_to_dict(route: RouteDecision) -> Dict[str, Any]:
    return {
        "mode": route.mode,
        "provider": route.provider,
        "model_name": route.model_name,
        "classification": dict(route.classification or {}),
        "model_override": route.model_override,
        "allow_fallback": bool(getattr(route, "allow_fallback", False)),
    }


def _route_from_dict(data: Any) -> Optional[RouteDecision]:
    if not isinstance(data, Mapping):
        return None
    try:
        return RouteDecision(
            mode=str(data.get("mode") or "local"),
            provider=str(data.get("provider") or "ollama"),
            model_name=data.get("model_name"),
            classification=dict(data.get("classification") or {}),
            model_override=data.get("model_override"),
            allow_fallback=bool(data.get("allow_fallback", False)),
        )
    except Exception:  # pragma: no cover - defensive
        return None


def _decision_from_dict(data: Any) -> Optional[Decision]:
    if not isinstance(data, Mapping):
        return None
    try:
        fallbacks = [
            DecisionStrategy(str(item))
            for item in (data.get("fallbacks") or [])
            if str(item) in {strategy.value for strategy in DecisionStrategy}
        ]
        return Decision(
            strategy=DecisionStrategy(str(data.get("strategy"))),
            confidence=float(data.get("confidence") or 0.0),
            rationale=str(data.get("rationale") or ""),
            risk=RiskLevel(str(data.get("risk") or "low")),
            requires_confirmation=bool(
                data.get("requires_confirmation", False)
            ),
            fallbacks=fallbacks,
            signals=[str(item) for item in (data.get("signals") or [])],
            scores={
                str(key): float(value)
                for key, value in (data.get("scores") or {}).items()
            },
            constraints=dict(data.get("constraints") or {}),
            metadata=dict(data.get("metadata") or {}),
            clarification_question=data.get("clarification_question"),
            decision_id=str(data.get("decision_id") or ""),
        )
    except Exception:  # pragma: no cover - defensive
        return None


def _outcome_review_from_dict(data: Any) -> Optional[OutcomeReview]:
    if not isinstance(data, Mapping):
        return None
    try:
        fallback = data.get("fallback_strategy")
        return OutcomeReview(
            action=OutcomeAction(str(data.get("action"))),
            reason=str(data.get("reason") or ""),
            fallback_strategy=(
                DecisionStrategy(str(fallback)) if fallback else None
            ),
            successful_steps=int(data.get("successful_steps") or 0),
            failed_steps=int(data.get("failed_steps") or 0),
            skipped_steps=int(data.get("skipped_steps") or 0),
        )
    except Exception:  # pragma: no cover - defensive
        return None


def _loop_result_from_state(
    state: Mapping[str, Any],
    *,
    task: Any,
    observer: ObservationEngine,
) -> ExecutionLoopResult:
    """Rebuild an :class:`ExecutionLoopResult` from a checkpoint state."""

    from app.agents.execution_loop import LoopIteration

    data = state if isinstance(state, Mapping) else {}
    outcomes = [
        item
        for item in (
            outcome_from_dict(raw) for raw in (data.get("outcomes") or [])
        )
        if item is not None
    ]
    iterations = [
        item
        for item in (
            iteration_from_dict(raw, observer=observer)
            for raw in (data.get("iterations") or [])
        )
        if item is not None
    ]
    if not outcomes and iterations:
        outcomes = [
            outcome for iteration in iterations for outcome in iteration.outcomes
        ]
    plan = plan_from_dict(
        data.get("current_plan") or data.get("final_plan")
    )
    reflection = reflection_from_dict(data.get("last_reflection"))
    if reflection is None and iterations:
        reflection = iterations[-1].reflection
    raw_status = str(data.get("loop_status") or "completed")
    try:
        status = LoopStatus(raw_status)
    except ValueError:  # pragma: no cover - defensive
        status = LoopStatus.COMPLETED
    return ExecutionLoopResult(
        loop_id=str(data.get("loop_id") or getattr(task, "loop_id", None) or ""),
        status=status,
        iterations=iterations,
        outcomes=outcomes,
        reflection=reflection,
        final_plan=plan,
        stop_reason=str(data.get("stop_reason") or "Recovered task state."),
        replans=int(data.get("replans") or 0),
        tool_call_count=int(data.get("tool_calls_used") or 0),
        duration_ms=int(data.get("duration_ms") or 0),
        task_id=getattr(task, "id", None),
        checkpoint_count=int(getattr(task, "checkpoint_count", 0) or 0),
        resumed=True,
        resumed_from_checkpoint=data.get("resumed_from_checkpoint"),
    )


class AgentOrchestrator:
    """Runs one agent turn using the configured tools and AI provider."""

    def __init__(
        self,
        *,
        runtime: Optional[ProviderRuntime] = None,
        planner: Optional[AgentPlanner] = None,
        executor: Optional[PlanExecutor] = None,
        decision_engine: Optional[AutonomousDecisionEngine] = None,
        tool_selector: Optional[ToolSelector] = None,
        execution_loop: Optional[AgentExecutionLoop] = None,
        loop_config: Optional[ExecutionLoopConfig] = None,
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
        self.tool_chaining_enabled = True
        try:
            from flask import current_app, has_app_context

            if has_app_context():
                self.tool_chaining_enabled = _config_bool(
                    current_app.config.get(
                        "AGENT_TOOL_CHAINING_ENABLED", True
                    ),
                    True,
                )
        except Exception:  # pragma: no cover - defensive
            pass
        self.executor = executor or PlanExecutor(
            max_steps=effective_max_steps,
            enable_chaining=self.tool_chaining_enabled,
        )
        if executor is not None and hasattr(executor, "enable_chaining"):
            executor.enable_chaining = self.tool_chaining_enabled

        if tool_selector is not None:
            self.tool_selector = tool_selector
        else:
            max_selected = 4
            allow_fallback = True
            try:
                from flask import current_app, has_app_context

                if has_app_context():
                    max_selected = int(
                        current_app.config.get("AGENT_MAX_SELECTED_TOOLS", 4)
                    )
                    allow_fallback = bool(
                        current_app.config.get(
                            "AGENT_TOOL_SELECTION_FALLBACK", True
                        )
                    )
            except Exception:  # pragma: no cover - defensive
                pass
            self.tool_selector = ToolSelector(
                max_tools=max_selected,
                allow_fallback_tools=allow_fallback,
            )

        self.execution_loop = execution_loop
        if loop_config is not None:
            self.loop_config = loop_config
        else:
            resolved_loop_config = ExecutionLoopConfig()
            try:
                from flask import current_app, has_app_context

                if has_app_context():
                    resolved_loop_config = ExecutionLoopConfig.from_config(
                        current_app.config
                    )
            except Exception:  # pragma: no cover - defensive
                pass
            self.loop_config = resolved_loop_config

        self.observation_engine = ObservationEngine()
        self.reflection_engine = ReflectionEngine(
            observer=self.observation_engine
        )
        try:
            from flask import current_app, has_app_context

            if has_app_context():
                self.observation_engine = ObservationEngine.from_config(
                    current_app.config
                )
                self.reflection_engine = ReflectionEngine(
                    observer=self.observation_engine,
                    config=ReflectionConfig.from_config(current_app.config),
                )
        except Exception:  # pragma: no cover - defensive
            pass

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
        task_id: Optional[str] = None,
        allow_approval: bool = False,
    ) -> Dict[str, Any]:
        """Execute a complete agent turn and return the formatted payload."""
        payload, _events = self._execute_turn(
            user=user,
            conversation_id=conversation_id,
            message=message,
            requested_model=requested_model,
            file_ids=file_ids,
            task_id=task_id,
            allow_approval=allow_approval,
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
        task_id: Optional[str] = None,
        allow_approval: bool = False,
    ) -> Iterator[AgentEvent]:
        """Execute an agent turn and yield ``(event_name, payload)`` tuples.

        The turn runs in a worker thread with its own app context so events
        (plan, tool calls, loop iterations, tokens) reach the client as they
        happen instead of being buffered until the answer is complete.
        """
        return self._stream_turn(
            conversation_id=conversation_id,
            message=message,
            requested_model=requested_model,
            file_ids=file_ids,
            task_id=task_id,
            user_id=getattr(user, "id", None),
            allow_approval=allow_approval,
        )

    def resume_task(
        self,
        *,
        user,
        task_id: str,
        user_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Resume an interrupted agent task from its latest checkpoint."""
        payload, _events = self._execute_turn(
            user=user,
            conversation_id=0,
            message="",
            requested_model="agent",
            file_ids=None,
            resume_task_id=task_id,
        )
        if not payload.get("success"):
            raise RuntimeError(
                payload.get("message")
                or "The AI provider could not produce an agent answer."
            )
        return payload

    def stream_resume(
        self,
        *,
        user,
        task_id: str,
        user_id: Optional[int] = None,
    ) -> Iterator[AgentEvent]:
        """Resume an interrupted task and yield ``(event_name, payload)``.

        Events are delivered live, exactly like :meth:`stream`.
        """
        return self._stream_turn(
            conversation_id=0,
            message="",
            requested_model="agent",
            file_ids=None,
            resume_task_id=task_id,
            user_id=getattr(user, "id", None),
        )

    def _stream_turn(
        self,
        *,
        conversation_id: int,
        message: str,
        requested_model: str,
        file_ids: Optional[List[int]],
        user_id: Optional[int],
        task_id: Optional[str] = None,
        resume_task_id: Optional[str] = None,
        allow_approval: bool = False,
    ) -> Iterator[AgentEvent]:
        """Run a turn on a worker thread and yield its events as they happen."""
        import queue
        import threading

        from flask import current_app

        app = current_app._get_current_object()
        outbound: "queue.Queue" = queue.Queue()
        end_marker = object()

        def worker() -> None:
            with app.app_context():
                from app.extensions import db
                from app.models import User

                try:
                    worker_user = (
                        db.session.get(User, user_id)
                        if user_id is not None
                        else None
                    )
                    if worker_user is None:
                        outbound.put((
                            "error",
                            {
                                "success": False,
                                "message": "User not found or inactive",
                            },
                        ))
                        return

                    self._execute_turn(
                        user=worker_user,
                        conversation_id=conversation_id,
                        message=message,
                        requested_model=requested_model,
                        file_ids=file_ids,
                        resume_task_id=resume_task_id,
                        task_id=task_id,
                        allow_approval=allow_approval,
                        sink=lambda name, payload: outbound.put(
                            (name, payload)
                        ),
                    )
                except (LookupError, ValueError) as error:
                    outbound.put((
                        "error",
                        {"success": False, "message": str(error)},
                    ))
                except Exception as error:
                    logger.warning(
                        "Agent turn failed while streaming (%s)",
                        type(error).__name__,
                    )
                    outbound.put((
                        "error",
                        {
                            "success": False,
                            "message": (
                                "The agent could not complete the request. "
                                "Check that Ollama is running and the Gemini "
                                "API key is configured."
                            ),
                        },
                    ))
                finally:
                    try:
                        db.session.remove()
                    except Exception:  # pragma: no cover - defensive
                        pass
                    outbound.put(end_marker)

        thread = threading.Thread(
            target=worker, name="agent-stream", daemon=True
        )
        thread.start()

        def events() -> Iterator[AgentEvent]:
            started = time.perf_counter()
            while True:
                try:
                    item = outbound.get(timeout=15)
                except queue.Empty:
                    # Keep the SSE connection alive during long silent steps.
                    yield "ping", {
                        "elapsed_ms": int(
                            (time.perf_counter() - started) * 1000
                        )
                    }
                    continue
                if item is end_marker:
                    break
                yield item

        return events()

    # ------------------------------------------------------------------
    # Turn execution
    # ------------------------------------------------------------------
    def _save_task_failure(
        self,
        task: Any,
        *,
        error_message: str,
        status: str = TASK_FAILED,
        details: Optional[Dict[str, Any]] = None,
    ) -> None:
        if task is None:
            return
        try:
            TaskPersistence.update_task(
                task,
                status=status,
                error_message=error_message,
                details=details,
            )
        except Exception:  # pragma: no cover - defensive
            pass

    def _generate_model_reflection(self, prompt: str, route: RouteDecision) -> str:
        """Ask the active provider for a JSON reflection verdict."""
        result = self.runtime.generate_messages(
            [
                {"role": "system", "content": MODEL_REFLECTION_SYSTEM},
                {"role": "user", "content": prompt},
            ],
            provider=route.provider,
            model=route.model_name,
            **_runtime_kwargs(
                self.runtime.generate_messages,
                allow_fallback=route.allow_fallback,
            ),
        )
        if isinstance(result, dict):
            return result.get("content") or ""
        return str(result or "")

    def _model_reflection_engine(
        self, route: RouteDecision
    ) -> Optional[ReflectionEngine]:
        """Model-backed reflection when enabled, otherwise the deterministic one."""
        from flask import current_app, has_app_context

        if not has_app_context() or not current_app.config.get(
            "AGENT_MODEL_REFLECTION_ENABLED", False
        ):
            return self.reflection_engine

        return ModelReflectionEngine(
            generate_fn=lambda prompt: self._generate_model_reflection(
                prompt, route
            ),
            observer=self.observation_engine,
            config=ReflectionConfig.from_config(current_app.config),
        )

    def _loop_reflector(self, route: RouteDecision):
        """Reflector callback for the execution loop (None = loop default)."""
        engine = self._model_reflection_engine(route)
        if engine is self.reflection_engine:
            return None

        def reflect(outcomes, message):
            batch = self.observation_engine.observe(outcomes)
            return engine.reflect_observations(batch, message)

        return reflect

    def _approval_callback(
        self,
        *,
        user,
        conversation,
        emit,
        allow_approval: bool,
    ):
        """Human-approval callback for confirmation-gated model tool calls.

        Returns ``None`` when approvals are not available, which keeps the
        existing safe behaviour (the gated tool is denied).
        """
        from flask import current_app, has_app_context

        if not allow_approval:
            return None
        if not has_app_context() or not current_app.config.get(
            "AGENT_HUMAN_APPROVAL_ENABLED", True
        ):
            return None

        from app.services.approval_service import ApprovalService

        def approve(call):
            tool_name = str(
                call.get("name") or call.get("tool_name") or "tool"
            )
            arguments = call.get("arguments")
            if not isinstance(arguments, dict):
                arguments = {}

            try:
                request_payload = ApprovalService.open_request(
                    user_id=user.id,
                    tool_name=tool_name,
                    arguments=arguments,
                    conversation_id=getattr(conversation, "id", None),
                )
            except Exception:
                logger.exception("Could not open an approval request")
                return False

            emit(
                "approval_required",
                {
                    **request_payload,
                    "message": (
                        f"Approval required before running {tool_name}."
                    ),
                },
            )

            try:
                outcome = ApprovalService.wait_for(
                    request_payload["approval_id"]
                )
            except Exception:
                logger.exception("Approval request failed")
                return False

            emit(
                "approval_resolved",
                {
                    "approval_id": request_payload["approval_id"],
                    "tool_name": tool_name,
                    "approved": bool(outcome.get("approved")),
                    "decision": outcome.get("decision"),
                    "reason": outcome.get("reason"),
                },
            )

            return bool(outcome.get("approved"))

        return approve

    def _execute_turn(
        self,
        *,
        user,
        conversation_id: int,
        message: str,
        requested_model: str,
        file_ids: Optional[List[int]],
        resume_task_id: Optional[str] = None,
        task_id: Optional[str] = None,
        sink: Optional[Any] = None,
        allow_approval: bool = False,
    ) -> Tuple[Dict[str, Any], List[AgentEvent]]:
        started = time.perf_counter()
        persistence_ready = TaskPersistence.available()
        task = None
        resumed = bool(resume_task_id)
        resumed_from_status: Optional[str] = None
        resume_checkpoint = None
        resume_state: Dict[str, Any] = {}
        resumed_from_checkpoint: Optional[int] = None

        if resumed:
            if not persistence_ready:
                raise LookupError("Agent task persistence is unavailable")
            if not TaskPersistence.recovery_enabled():
                raise ValueError("Checkpoint recovery is disabled")
            task = TaskPersistence.get_task(resume_task_id, user_id=user.id)
            if task is None:
                raise LookupError("Agent task not found")
            if task.status not in RECOVERABLE_TASK_STATUSES:
                raise ValueError(
                    "Agent task cannot be resumed from status "
                    f"'{task.status}'"
                )
            resumed_from_status = task.status
            if task.conversation_id is None:
                raise ValueError("Agent task has no conversation to resume")
            conversation_id = task.conversation_id
            message = task.message or message
            resume_checkpoint = TaskPersistence.latest_checkpoint(task)
            if resume_checkpoint is not None:
                resume_state = dict(resume_checkpoint.state or {})
                resumed_from_checkpoint = resume_checkpoint.sequence
            turn = ConversationService.prepare_resume(
                user, conversation_id, message
            )
        else:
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
            enable_chaining=self.tool_chaining_enabled,
        )

        if persistence_ready:
            if resumed and task is not None:
                TaskPersistence.update_task(
                    task,
                    status=TASK_RUNNING,
                    details={
                        "resumed": True,
                        "resumed_from_checkpoint": resumed_from_checkpoint,
                        "route": _route_to_dict(route),
                        "requested_model": requested_model,
                    },
                )
            elif task_id:
                task = TaskPersistence.get_task(task_id, user_id=user.id)
                if task is None:
                    task = TaskPersistence.create_task(
                        task_id=task_id,
                        user_id=user.id,
                        conversation_id=conversation.id,
                        message=message,
                        status=TASK_RUNNING,
                        details={
                            "route": _route_to_dict(route),
                            "requested_model": requested_model,
                        },
                    )
                elif task.status not in RECOVERABLE_TASK_STATUSES:
                    task_id = None
                    task = None
            if task is None and not resumed:
                task = TaskPersistence.create_task(
                    user_id=user.id,
                    conversation_id=conversation.id,
                    message=message,
                    status=TASK_RUNNING,
                    details={
                        "route": _route_to_dict(route),
                        "requested_model": requested_model,
                    },
                )

        events: List[AgentEvent] = []

        def emit(name: str, payload: Dict[str, Any]) -> None:
            events.append((name, payload))
            # Live consumers (SSE) receive each event as it happens. A broken
            # sink must never abort the turn itself.
            if sink is not None:
                try:
                    sink(name, payload)
                except Exception:  # pragma: no cover - defensive
                    logger.debug("Agent event sink failed", exc_info=True)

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
                "task_id": getattr(task, "id", None),
                "resumed": resumed,
                "resumed_from_checkpoint": resumed_from_checkpoint,
            },
        )
        if resumed:
            emit(
                "task_resumed",
                {
                    "task_id": getattr(task, "id", None),
                    "conversation_id": conversation.id,
                    "status": TASK_RUNNING,
                    "resumed_from_checkpoint": resumed_from_checkpoint,
                    "checkpoint_count": getattr(task, "checkpoint_count", 0),
                    "plan_id": (
                        resume_state.get("current_plan", {}) or {}
                    ).get("plan_id")
                    if isinstance(resume_state.get("current_plan"), dict)
                    else None,
                },
            )

        available_tools = planner.available_tool_names()
        has_prior_history = bool(
            len(turn["history"]) > 1
            or any(
                getattr(item, "role", None) == "assistant"
                for item in turn["history"]
            )
        )

        if resumed:
            restored_plan = None
            candidate_plan = plan_from_dict(
                resume_state.get("current_plan")
                or resume_state.get("final_plan")
            )
            if candidate_plan is not None and not candidate_plan.is_empty:
                restored_plan = candidate_plan
            if restored_plan is None and task is not None:
                stored_plan = (task.details or {}).get("plan")
                candidate_plan = plan_from_dict(stored_plan)
                if candidate_plan is not None and not candidate_plan.is_empty:
                    restored_plan = candidate_plan
            if restored_plan is not None:
                plan = restored_plan
            else:
                plan = planner.plan(
                    message,
                    available_tools=available_tools,
                    documents=agent_context.documents,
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
            decision = _decision_from_dict(resume_state.get("decision"))
            if decision is None and task is not None:
                decision = _decision_from_dict(
                    (task.details or {}).get("decision")
                )
            if decision is None:
                decision = self.decision_engine.decide(decision_context)
                if (
                    decision.strategy == DecisionStrategy.MODEL_PLAN
                    and plan.is_empty
                ):
                    plan = self._plan_with_model(
                        planner,
                        message=message,
                        route=route,
                        available_tools=available_tools,
                        documents=agent_context.documents,
                        context_text=agent_context.context_text,
                    )
        else:
            plan = planner.plan(
                message,
                available_tools=available_tools,
                documents=agent_context.documents,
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
                        "Model-assisted planner produced a validated plan "
                        f"with {plan.task_count} task(s)."
                    )
                    decision.metadata["plan_source"] = "model"
                    decision.metadata["planned_task_count"] = plan.task_count
                    decision.signals = list(
                        dict.fromkeys(
                            [*decision.signals, "model_plan_validated"]
                        )
                    )

        if task is not None and persistence_ready:
            TaskPersistence.update_task(
                task,
                details={
                    "route": _route_to_dict(route),
                    "decision": decision.to_dict(),
                    "plan": plan.to_dict(),
                    "strategy": decision.strategy.value,
                    "intent": plan.intent,
                    "requested_model": requested_model,
                    "resumed": resumed,
                },
            )

        tool_calls: List[Dict[str, Any]] = []
        reflection: Optional[Reflection] = None
        outcome_review: Optional[OutcomeReview] = None
        tool_selection: Optional[ToolSelection] = None
        selection_context: Optional[ToolSelectionContext] = None
        tool_selection_payload: Optional[Dict[str, Any]] = None
        tool_selections_history: List[Dict[str, Any]] = []
        execution_loop_payload: Optional[Dict[str, Any]] = None
        observations_payload: Optional[Dict[str, Any]] = None
        tool_chain_payload: Optional[Dict[str, Any]] = None
        result: Dict[str, Any] = {}
        provider = route.provider
        model_name = route.model_name
        sources: List[Any] = []
        classification: Dict[str, Any] = route.classification

        if decision.strategy == DecisionStrategy.MODEL_TOOLS:
            selection_context = ToolSelectionContext(
                message=message,
                documents=list(agent_context.documents or []),
                has_prior_history=has_prior_history,
                allowed_tools=list(available_tools),
                allowed_permissions=tuple(
                    self.decision_engine.policy.allowed_permissions
                ),
                tool_autonomy_enabled=(
                    self.decision_engine.policy.tool_autonomy_enabled
                ),
                user_id=user.id,
            )
            tool_selection = self.tool_selector.select(selection_context)
            tool_selection_payload = tool_selection.to_dict()
            decision.metadata["tool_selection_id"] = (
                tool_selection.selection_id
            )
            decision.metadata["selected_tools"] = (
                tool_selection.autonomous_tool_names
            )
            if tool_selection.gated_tool_names:
                decision.metadata["gated_tools"] = (
                    tool_selection.gated_tool_names
                )
            decision.signals = list(
                dict.fromkeys(
                    [
                        *decision.signals,
                        *(
                            f"selected_tool:{name}"
                            for name in tool_selection.autonomous_tool_names
                        ),
                    ]
                )
            )

        emit("decision", decision.to_dict())
        plan_chain_summary = build_chain_summary(
            plan.plan_id, build_chain_links(plan)
        )
        tool_chain_payload = plan_chain_summary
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
                "chain": plan_chain_summary,
            },
        )

        if not plan.is_empty and decision.strategy in (
            DecisionStrategy.DETERMINISTIC_PLAN,
            DecisionStrategy.MODEL_PLAN,
        ):
            loop_runner = self.execution_loop or AgentExecutionLoop(
                executor=self.executor,
                planner=planner,
                config=self.loop_config,
            )
            replanner = (
                self._build_replanner(
                    planner,
                    message=message,
                    route=route,
                    available_tools=available_tools,
                    documents=agent_context.documents,
                    context_text=agent_context.context_text,
                )
                if self.use_model_planner
                else None
            )
            loop_already_completed = bool(
                resumed
                and resume_state
                and (
                    str(resume_state.get("loop_status") or "")
                    == "completed"
                    or resumed_from_status == TASK_AWAITING_ANSWER
                )
            )
            if loop_already_completed:
                loop_result = _loop_result_from_state(
                    resume_state,
                    task=task,
                    observer=getattr(
                        loop_runner, "observer", self.observation_engine
                    ),
                )
                loop_result.resumed_from_checkpoint = (
                    resumed_from_checkpoint
                    if resumed_from_checkpoint is not None
                    else loop_result.resumed_from_checkpoint
                )
                execution_loop_payload = loop_result.to_dict()
                emit("loop_end", execution_loop_payload)
                if loop_result.iterations:
                    emit(
                        "observation",
                        {
                            "loop_id": loop_result.loop_id,
                            "iteration": loop_result.iteration_count,
                            "plan_id": plan.plan_id,
                            **loop_result.observations.to_dict(),
                        },
                    )
            elif resumed and task is not None:
                loop_result = loop_runner.run(
                    plan,
                    user_id=user.id,
                    conversation_id=conversation.id,
                    message=message,
                    emit=emit,
                    replanner=replanner,
                    reflector=self._loop_reflector(route),
                    resume_task_id=task.id,
                    defer_completion=True,
                    emit_resume_event=False,
                )
                execution_loop_payload = loop_result.to_dict()
            else:
                loop_result = loop_runner.run(
                    plan,
                    user_id=user.id,
                    conversation_id=conversation.id,
                    message=message,
                    emit=emit,
                    replanner=replanner,
                    reflector=self._loop_reflector(route),
                    task_id=getattr(task, "id", None),
                    defer_completion=True,
                )
                execution_loop_payload = loop_result.to_dict()
            if (
                task is None
                and persistence_ready
                and loop_result.task_id
            ):
                task = TaskPersistence.get_task(
                    loop_result.task_id, user_id=user.id
                )
            observations_payload = loop_result.observations.to_dict()
            if execution_loop_payload.get("chain") is not None:
                tool_chain_payload = execution_loop_payload["chain"]
            if loop_result.final_plan is not None:
                plan = loop_result.final_plan
            outcomes: List[StepOutcome] = loop_result.outcomes
            reflection = loop_result.reflection or planner.reflect(
                outcomes, message
            )
            emit("reflection", reflection.to_dict())
            review_outcomes = outcomes
            if (
                loop_result.iteration_count > 1
                and loop_result.iterations
            ):
                review_outcomes = loop_result.iterations[-1].outcomes
            outcome_review = self.decision_engine.review_outcomes(
                decision_context,
                decision,
                review_outcomes,
                reflection,
            )
            emit("outcome_decision", outcome_review.to_dict())
            if task is not None and persistence_ready:
                TaskPersistence.update_task(
                    task,
                    details={
                        "outcome_review": outcome_review.to_dict(),
                        "execution_loop_status": loop_result.status.value,
                        "iteration_count": loop_result.iteration_count,
                        "tool_call_count": len(outcomes),
                    },
                )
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
                **_runtime_kwargs(
                    self.runtime.generate_answer,
                    allow_fallback=route.allow_fallback,
                ),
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
                    **_runtime_kwargs(
                        self.runtime.generate_answer,
                        allow_fallback=route.allow_fallback,
                    ),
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
                # Model-driven tool use with request-aware dynamic selection.
                if tool_selection is None:
                    selection_context = ToolSelectionContext(
                        message=message,
                        documents=list(agent_context.documents or []),
                        has_prior_history=has_prior_history,
                        allowed_tools=list(available_tools),
                        allowed_permissions=tuple(
                            self.decision_engine.policy.allowed_permissions
                        ),
                        tool_autonomy_enabled=(
                            self.decision_engine.policy.tool_autonomy_enabled
                        ),
                        user_id=user.id,
                    )
                    tool_selection = self.tool_selector.select(
                        selection_context
                    )
                    tool_selection_payload = tool_selection.to_dict()

                emit("tool_selection", tool_selection_payload or {})

                if not tool_selection.has_tools:
                    reflection = Reflection(
                        verdict="complete",
                        reason=(
                            "No relevant tool was selected for this "
                            "request; answering directly."
                        ),
                    )
                    result = self.runtime.generate_answer(
                        message,
                        mode=route.mode,
                        context=agent_context.context_text or None,
                        model_override=route.model_override,
                        **_runtime_kwargs(
                            self.runtime.generate_answer,
                            allow_fallback=route.allow_fallback,
                        ),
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
                    base_messages = list(agent_context.messages or [])
                    if not any(
                        item.get("role") == "user"
                        and item.get("content") == message
                        for item in base_messages
                    ):
                        base_messages.append(
                            {"role": "user", "content": message}
                        )

                    def emit_call(name: str, payload: Dict[str, Any]) -> None:
                        # Forward immediately so tool start/result and streamed
                        # tokens reach the UI in real time.
                        emit(name, payload)

                    model_loop_id = f"loop_{uuid.uuid4().hex[:10]}"
                    model_max_tool_calls = max(
                        1,
                        min(
                            self.max_tool_steps,
                            self.loop_config.max_tool_calls
                            or self.max_tool_steps,
                        ),
                    )
                    emit(
                        "loop_start",
                        {
                            "loop_id": model_loop_id,
                            "strategy": decision.strategy.value,
                            "plan_id": plan.plan_id,
                            "max_iterations": model_max_tool_calls + 1,
                            "max_tool_calls": model_max_tool_calls,
                            "max_replans": 0,
                            "time_budget_ms": self.loop_config.time_budget_ms,
                        },
                    )
                    stream_meta: Dict[str, Any] = {}
                    generate_kwargs = _runtime_kwargs(
                        self.runtime.generate_messages,
                        allow_fallback=route.allow_fallback,
                    )
                    stream_kwargs = _runtime_kwargs(
                        self.runtime.stream_messages,
                        allow_fallback=route.allow_fallback,
                        state=stream_meta,
                    )
                    caller = AIFunctionCaller(
                        generate_fn=lambda msgs, mdl: self.runtime.generate_messages(
                            msgs,
                            provider=route.provider,
                            model=mdl,
                            **generate_kwargs,
                        ),
                        stream_fn=lambda msgs, mdl: self.runtime.stream_messages(
                            msgs,
                            provider=route.provider,
                            model=mdl,
                            **stream_kwargs,
                        ),
                        max_steps=model_max_tool_calls,
                        enable_chaining=self.tool_chaining_enabled,
                    )
                    call_result = caller.run(
                        messages=base_messages,
                        model=route.model_name,
                        user_id=user.id,
                        conversation_id=conversation.id,
                        emit=emit_call,
                        selection=tool_selection,
                        selection_context=selection_context,
                        tool_selector=self.tool_selector,
                        on_confirm=self._approval_callback(
                            user=user,
                            conversation=conversation,
                            emit=emit,
                            allow_approval=allow_approval,
                        ),
                    )
                    if stream_meta.get("provider"):
                        route_provider = stream_meta["provider"]
                        route = RouteDecision(
                            **{
                                **route.__dict__,
                                "provider": route_provider,
                                "allow_fallback": False,
                            }
                        )
                        call_result["provider"] = route_provider
                        if stream_meta.get("fallback_from"):
                            call_result["fallback_from"] = stream_meta[
                                "fallback_from"
                            ]
                            call_result["fallback_reason"] = stream_meta.get(
                                "fallback_reason"
                            )

                    model_tool_calls = list(
                        call_result.get("tool_calls") or []
                    )
                    loop_iterations = list(
                        call_result.get("iterations") or []
                    )
                    loop_succeeded = bool(call_result.get("success"))
                    loop_status = call_result.get("loop_status") or (
                        "completed" if loop_succeeded else "aborted"
                    )
                    loop_stop_reason = call_result.get("stop_reason") or (
                        "Model-driven tool loop completed."
                        if loop_succeeded
                        else (
                            call_result.get("message")
                            or "Tool use could not produce an answer."
                        )
                    )
                    model_observations = (
                        self.observation_engine.from_tool_calls(
                            model_tool_calls
                        )
                    )
                    model_tool_chain = call_result.get("tool_chain")
                    if model_tool_chain is not None:
                        tool_chain_payload = model_tool_chain
                    observations_payload = model_observations.to_dict()
                    if model_tool_calls:
                        model_reflection = (
                            self._model_reflection_engine(route)
                            .reflect_observations(
                                model_observations, message
                            )
                        )
                    else:
                        model_reflection = Reflection(
                            verdict="complete" if loop_succeeded else "abort",
                            reason=loop_stop_reason,
                        )
                    reflection = model_reflection
                    emit(
                        "observation",
                        {
                            "loop_id": model_loop_id,
                            "iteration": len(loop_iterations),
                            "plan_id": plan.plan_id,
                            **model_observations.to_dict(),
                        },
                    )
                    execution_loop_payload = {
                        "loop_id": model_loop_id,
                        "status": loop_status,
                        "stop_reason": loop_stop_reason,
                        "iterations": loop_iterations,
                        "iteration_count": len(loop_iterations),
                        "replans": 0,
                        "tool_call_count": len(model_tool_calls),
                        "outcomes": [],
                        "observations": observations_payload,
                        "tool_calls": model_tool_calls,
                        "successful_steps": sum(
                            1
                            for call in model_tool_calls
                            if call.get("status") == "success"
                        ),
                        "failed_steps": sum(
                            1
                            for call in model_tool_calls
                            if call.get("status") == "failed"
                        ),
                        "skipped_steps": 0,
                        "reflection": model_reflection.to_dict(),
                        "final_plan": None,
                        "chain": model_tool_chain,
                        "duration_ms": int(
                            (time.perf_counter() - started) * 1000
                        ),
                    }
                    emit("loop_end", execution_loop_payload)
                    emit("reflection", model_reflection.to_dict())

                    tool_selections_history = list(
                        call_result.get("tool_selections") or []
                    )
                    if call_result.get("tool_selection"):
                        tool_selection_payload = call_result[
                            "tool_selection"
                        ]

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
                        self._save_task_failure(
                            task,
                            error_message=error_message,
                            details={
                                "execution_loop": execution_loop_payload,
                                "loop_status": loop_status,
                            },
                        )
                        partial_answer = (
                            call_result.get("partial_answer") or ""
                        ).strip()
                        if not any(name == "error" for name, _ in events):
                            emit(
                                "error",
                                {
                                    "success": False,
                                    "message": error_message,
                                    "partial": bool(partial_answer),
                                },
                            )
                        return (
                            {
                                "success": False,
                                "message": error_message,
                                "partial_answer": partial_answer,
                                "partial": bool(partial_answer),
                                "conversation_id": conversation.id,
                                "agent_mode": True,
                                "tool_selection": tool_selection_payload,
                                "execution_loop": execution_loop_payload,
                                "task_id": getattr(task, "id", None),
                                "resumed": resumed,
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
                        self._save_task_failure(
                            task,
                            error_message=error_message,
                            details={
                                "execution_loop": execution_loop_payload,
                                "loop_status": loop_status,
                            },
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
                                "tool_selection": tool_selection_payload,
                                "execution_loop": execution_loop_payload,
                                "task_id": getattr(task, "id", None),
                                "resumed": resumed,
                            },
                            events,
                        )

                    provider = call_result.get("provider") or provider
                    model_name = (
                        call_result.get("model")
                        or model_name
                        or route.model_name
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
        payload["tool_selection"] = tool_selection_payload
        if tool_selections_history:
            payload["tool_selections"] = tool_selections_history
        payload["execution_loop"] = execution_loop_payload
        payload["observations"] = observations_payload
        payload["tool_chain"] = tool_chain_payload
        if plan.steps:
            payload["intent"] = plan.intent
        elif plan.intent != "general":
            payload["intent"] = plan.intent

        if task is not None and persistence_ready:
            loop_status_value = None
            if isinstance(execution_loop_payload, dict):
                loop_status_value = execution_loop_payload.get("status")
            final_task_status = (
                TASK_CANCELLED
                if loop_status_value == "cancelled"
                else TASK_COMPLETED
            )
            task_result = {
                "task_id": task.id,
                "answer": answer,
                "provider": provider,
                "model": model_name,
                "conversation_id": conversation.id,
                "assistant_message_id": assistant_message.id,
                "tools": payload.get("tools", []),
                "tool_calls": tool_calls,
                "plan": plan.to_dict(),
                "reflection": (
                    reflection.to_dict() if reflection else None
                ),
                "execution_loop": execution_loop_payload,
                "resumed": resumed,
            }
            try:
                TaskPersistence.update_task(
                    task,
                    status=final_task_status,
                    result=task_result,
                    details={
                        "provider": provider,
                        "model": model_name,
                        "classification": classification,
                        "assistant_message_id": assistant_message.id,
                        "tool_selection": tool_selection_payload,
                        "outcome_review": (
                            outcome_review.to_dict()
                            if outcome_review
                            else None
                        ),
                        "execution_loop_status": loop_status_value,
                        "resumed": resumed,
                    },
                )
                stored_state = TaskPersistence.latest_state(task) or {}
                if not isinstance(stored_state, dict):
                    stored_state = {}
                final_state = dict(stored_state)
                final_state.update(
                    {
                        "task_id": task.id,
                        "current_plan": plan_to_dict(plan),
                        "final_answer": answer,
                        "assistant_message_id": assistant_message.id,
                        "provider": provider,
                        "model": model_name,
                        "loop_status": loop_status_value or "completed",
                        "completed": True,
                    }
                )
                TaskPersistence.save_checkpoint(
                    task,
                    final_state,
                    phase="completed",
                    status=final_task_status,
                    summary="agent turn completed",
                )
                task_snapshot = TaskPersistence.get_task(
                    task.id, user_id=user.id
                )
            except Exception:  # pragma: no cover - defensive
                task_snapshot = task
            payload["task_id"] = getattr(task_snapshot, "id", task.id)
            payload["resumed"] = resumed
            payload["task"] = (
                task_snapshot.to_dict(include_result=False)
                if task_snapshot is not None
                else None
            )
            payload["checkpoint_count"] = getattr(
                task_snapshot, "checkpoint_count", 0
            )
        else:
            payload["task_id"] = getattr(task, "id", None)
            payload["resumed"] = resumed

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
                "tool_selection": payload.get("tool_selection"),
                "tool_selections": payload.get("tool_selections", []),
                "execution_loop": payload.get("execution_loop"),
                "observations": payload.get("observations"),
                "tool_chain": payload.get("tool_chain"),
                "sources": payload["sources"],
                "response_time_ms": elapsed_ms,
                "task_id": payload.get("task_id"),
                "resumed": resumed,
                "task": payload.get("task"),
                "checkpoint_count": payload.get("checkpoint_count", 0),
            },
        )
        return payload, events

    def _build_replanner(
        self,
        planner: AgentPlanner,
        *,
        message: str,
        route: RouteDecision,
        available_tools: List[str],
        documents: List[Dict[str, Any]],
        context_text: str,
    ):
        """Return a model-backed replanner for opt-in model planning.

        Replanning is only enabled when model-assisted planning is on; the
        deterministic loop still records observations/reflection and reports
        failures without silently spending extra model calls.
        """
        if not self.use_model_planner:
            return None

        def replanner(request: ReplanRequest) -> Optional[ExecutionPlan]:
            observations = format_tool_results(list(request.outcomes))
            reflection = request.reflection
            reflection_text = (
                f"{reflection.verdict}: {reflection.reason}"
                if reflection is not None
                else "incomplete"
            )
            replan_message = (
                f"{message}\n\n"
                "The previous execution plan did not complete successfully. "
                "Produce a revised JSON plan for the original request using "
                "different or additional valid tool steps. Never repeat a "
                "tool call that already failed with the same arguments.\n\n"
                f"Loop iteration: {request.iteration}\n"
                f"Reflection: {reflection_text}\n\n"
                f"Observed outcomes:\n{observations or '(none)'}"
            )
            plan = self._plan_with_model(
                planner,
                message=replan_message,
                route=route,
                available_tools=available_tools,
                documents=documents,
                context_text=context_text,
            )
            return None if plan.is_empty else plan

        return replanner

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
                **_runtime_kwargs(
                    self.runtime.generate_messages,
                    allow_fallback=route.allow_fallback,
                ),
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
            logger.warning(
                "Model-assisted planning failed (%s)",
                type(exc).__name__,
            )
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
