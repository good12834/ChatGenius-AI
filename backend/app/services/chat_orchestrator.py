import logging
import re
import time

from flask import current_app
from sqlalchemy import select

from app.extensions import db
from app.agents.ai_router import UnifiedAIRouter
from app.agents.orchestrator import AgentOrchestrator
from app.agents.provider_runtime import ProviderRuntime
from app.agents.query_classifier import QueryClassifier
from app.models import UserSettings
from app.services import ollama_service
from app.services.conversation_service import ConversationService
from app.services.memory_service import build_context_messages
from app.services.response_service import ResponseService
from app.services.tool_registry import ToolRegistry
from app.services.tool_execution_service import ToolExecutionService
from app.services.tool_router import ToolRouter

logger = logging.getLogger(__name__)


def _get_user_settings(user_id):
    return db.session.scalar(
        select(UserSettings).where(UserSettings.user_id == user_id)
    )


def _resolve_stream_route(message, requested_model):
    """Determine provider, mode, classification, and optional explicit model."""
    selection = (requested_model or "auto").strip().lower()
    mode_map = {
        "gemini": "cloud",
        "ollama": "local",
    }
    mapped_mode = mode_map.get(selection, selection)

    if mapped_mode in ("auto", "local", "cloud", "web", "research"):
        classification = QueryClassifier.classify(
            message, requested_mode=mapped_mode
        )
        if (
            mapped_mode == "auto"
            and classification["provider"] == "gemini"
            and not classification["web_search"]
            and not current_app.config.get("GEMINI_ENABLED", False)
        ):
            classification = {
                **classification,
                "intent": "local",
                "provider": "ollama",
                "reason": "Gemini is disabled; routed to local Ollama.",
            }
        return mapped_mode, classification, None

    classification = QueryClassifier.classify(message)
    classification.update({
        "intent": "local",
        "provider": "ollama",
        "web_search": False,
        "research": False,
        "reason": "A specific local Ollama model was selected.",
    })
    return "local", classification, requested_model


class ChatOrchestrator:
    """Coordinates history, tools, model choice and response persistence."""

    @staticmethod
    def run(user, conversation_id, message, requested_model, file_ids=None):
        if (requested_model or "").strip().lower() == "agent":
            return AgentOrchestrator(
                use_model_planner=bool(
                    current_app.config.get("AGENT_MODEL_PLANNING", False)
                )
            ).run(
                user=user,
                conversation_id=conversation_id,
                message=message,
                requested_model="agent",
                file_ids=file_ids,
                allow_approval=True,
            )

        started = time.perf_counter()

        turn = ConversationService.prepare(
            user, conversation_id, message, file_ids
        )

        previous = turn["history"][:-1]
        document_context = turn["document_context"] or ""
        conversation = turn["conversation"]

        # Fetch user settings for memory-aware personalization.
        user_settings = _get_user_settings(user.id)

        # Build memory-aware context when the conversation has memory enabled.
        if conversation.memory_enabled:
            context = build_context_messages(
                previous,
                user.id,
                document_context=document_context,
                user_settings=user_settings,
            )
        elif previous or document_context:
            context = ConversationService.build_context(
                previous, document_context
            )
        else:
            context = None

        # Automatic read-only tool detection (calculator, date/time).
        # Runs before any AI provider so private content never leaves the
        # local tool engine unless an explicit tool is matched.
        tool_result = ToolRouter.execute_if_needed(
            message=message,
            user_id=user.id,
            conversation_id=conversation.id,
        )
        if tool_result is not None and tool_result["execution"]["success"]:
            elapsed_ms = int((time.perf_counter() - started) * 1000)
            raw = tool_result["execution"]["result"]
            detail = (
                raw.get("result", raw.get("utc_time", raw))
                if isinstance(raw, dict)
                else raw
            )
            tool_answer = (
                f"I used the {tool_result['tool_name']} tool. "
                f"Result: {detail}"
            )
            assistant_message = ConversationService.save_assistant(
                conversation=turn["conversation"],
                answer=tool_answer,
                provider="tool",
                model_name=tool_result["tool_name"],
                elapsed_ms=elapsed_ms,
            )
            return ResponseService.format(
                {
                    "provider": "tool",
                    "model": tool_result["tool_name"],
                    "answer": tool_answer,
                    "grounded": False,
                    "sources": [],
                    "classification": {
                        "intent": "tool",
                        "provider": "tool",
                    },
                },
                user_message=turn["user_message"],
                assistant_message=assistant_message,
                elapsed_ms=elapsed_ms,
                tools=[tool_result["tool_name"]],
                requested_model=requested_model,
            )

        classification = (
            {"provider": "gemini" if requested_model in ("gemini", "cloud")
             else "ollama"}
        )

        try:
            result = UnifiedAIRouter.generate(
                message,
                requested_model,
                context=context,
                allow_fallback=(
                    (requested_model or "auto").strip().lower() == "auto"
                ),
            )
        except Exception:
            elapsed_ms = int((time.perf_counter() - started) * 1000)
            ConversationService.log_failure(
                user.id,
                conversation_id,
                classification["provider"],
                elapsed_ms,
            )
            raise

        answer = (result.get("answer") or "").strip()
        if not answer:
            elapsed_ms = int((time.perf_counter() - started) * 1000)
            ConversationService.log_failure(
                user.id,
                conversation_id,
                result.get("provider") or classification["provider"],
                elapsed_ms,
            )
            raise RuntimeError("The AI provider returned an empty answer.")

        elapsed_ms = int((time.perf_counter() - started) * 1000)

        assistant_message = ConversationService.save_assistant(
            conversation=turn["conversation"],
            answer=answer,
            provider=result.get("provider"),
            model_name=result.get("model"),
            elapsed_ms=elapsed_ms,
        )

        result_classification = result.get("classification") or classification
        tools = ToolRegistry.used(
            result_classification,
            result,
            has_documents=bool(document_context),
            has_history=bool(previous),
        )

        return ResponseService.format(
            result,
            user_message=turn["user_message"],
            assistant_message=assistant_message,
            elapsed_ms=elapsed_ms,
            tools=tools,
            requested_model=requested_model,
        )

    @staticmethod
    def stream(user, conversation_id, message, requested_model, file_ids=None):
        """Prepare the turn synchronously, then yield (event, data) SSE tuples."""
        if (requested_model or "").strip().lower() == "agent":
            return AgentOrchestrator(
                use_model_planner=bool(
                    current_app.config.get("AGENT_MODEL_PLANNING", False)
                )
            ).stream(
                user=user,
                conversation_id=conversation_id,
                message=message,
                requested_model="agent",
                file_ids=file_ids,
                allow_approval=True,
            )

        started = time.perf_counter()
        turn = ConversationService.prepare(
            user, conversation_id, message, file_ids
        )

        previous = turn["history"][:-1]
        document_context = turn["document_context"] or ""
        conversation = turn["conversation"]

        # Fetch user settings for memory-aware personalization.
        user_settings = _get_user_settings(user.id)

        # Build memory-aware context when the conversation has memory enabled.
        if conversation.memory_enabled:
            context = build_context_messages(
                previous,
                user.id,
                document_context=document_context,
                user_settings=user_settings,
            )
        elif previous or document_context:
            context = ConversationService.build_context(
                previous, document_context
            )
        else:
            context = None
        request_prompt = (
            f"{context}\n\nCurrent question:\n{message}"
            if context
            else message
        )

        mapped_mode, classification, explicit_ollama_model = (
            _resolve_stream_route(message, requested_model)
        )
        user_msg_dict = turn["user_message"].to_dict()
        has_docs = bool(document_context)
        has_history = bool(previous)

        def _generate_events():
            # Automatic read-only tool detection (calculator, date/time).
            # Runs before any AI provider so private content never leaves the
            # local tool engine unless an explicit tool is matched.
            tool_detection = ToolRouter.detect(message)
            if tool_detection is not None:
                yield "tool_start", {
                    "tool_name": tool_detection["tool_name"],
                    "arguments": tool_detection["arguments"],
                }
                tool_result = ToolExecutionService.execute(
                    user_id=user.id,
                    tool_name=tool_detection["tool_name"],
                    arguments=tool_detection["arguments"],
                    conversation_id=conversation.id,
                )
                yield "tool_result", {
                    "tool_name": tool_detection["tool_name"],
                    "arguments": tool_detection["arguments"],
                    "execution": tool_result,
                }
                if tool_result["success"]:
                    raw = tool_result["result"]
                    detail = (
                        raw.get("result", raw.get("utc_time", raw))
                        if isinstance(raw, dict)
                        else raw
                    )
                    answer = (
                        f"I used the {tool_detection['tool_name']} tool. "
                        f"Result: {detail}"
                    )
                    elapsed_ms = int((time.perf_counter() - started) * 1000)
                    assistant_message = ConversationService.save_assistant(
                        conversation=turn["conversation"],
                        answer=answer,
                        provider="tool",
                        model_name=tool_detection["tool_name"],
                        elapsed_ms=elapsed_ms,
                    )
                    payload = ResponseService.format(
                        {
                            "provider": "tool",
                            "model": tool_detection["tool_name"],
                            "answer": answer,
                            "grounded": False,
                            "sources": [],
                            "classification": {
                                "intent": "tool",
                                "provider": "tool",
                            },
                        },
                        user_message=turn["user_message"],
                        assistant_message=assistant_message,
                        elapsed_ms=elapsed_ms,
                        tools=[tool_detection["tool_name"]],
                        requested_model=requested_model,
                    )
                    for chunk in (
                        re.findall(r"\S+\s*", answer) or [answer]
                    ):
                        yield "token", {"content": chunk}
                    yield "done", {
                        "success": True,
                        "assistant_message": payload["assistant_message"],
                        "provider": payload["provider"],
                        "model": payload["model_name"],
                        "intent": payload["intent"],
                        "tools": payload["tools"],
                        "response_time_ms": payload["response_time_ms"],
                    }
                else:
                    yield "error", {
                        "success": False,
                        "message": "Tool execution failed.",
                    }
                return

            provider = classification["provider"]
            intent = classification.get("intent")
            allow_fallback = mapped_mode == "auto"

            if classification.get("web_search"):
                try:
                    result = UnifiedAIRouter.generate(
                        message,
                        requested_model,
                        context=context,
                        allow_fallback=allow_fallback,
                    )
                except Exception as error:
                    elapsed_ms = int((time.perf_counter() - started) * 1000)
                    ConversationService.log_failure(
                        user.id, conversation_id, provider, elapsed_ms
                    )
                    logger.warning(
                        "Unified streaming search failed (%s)",
                        type(error).__name__,
                    )
                    yield "error", {
                        "success": False,
                        "message": (
                            "The AI provider could not answer the search "
                            "request."
                        ),
                    }
                    return

                answer = (result.get("answer") or "").strip()
                if not answer:
                    elapsed_ms = int((time.perf_counter() - started) * 1000)
                    ConversationService.log_failure(
                        user.id,
                        conversation_id,
                        result.get("provider") or provider,
                        elapsed_ms,
                    )
                    yield "error", {
                        "success": False,
                        "message": "The AI provider returned an empty answer.",
                    }
                    return

                elapsed_ms = int((time.perf_counter() - started) * 1000)
                assistant_message = ConversationService.save_assistant(
                    conversation=turn["conversation"],
                    answer=answer,
                    provider=result.get("provider"),
                    model_name=result.get("model"),
                    elapsed_ms=elapsed_ms,
                )
                result_classification = (
                    result.get("classification") or classification
                )
                tools = ToolRegistry.used(
                    result_classification,
                    result,
                    has_documents=has_docs,
                    has_history=has_history,
                )
                payload = ResponseService.format(
                    result,
                    user_message=turn["user_message"],
                    assistant_message=assistant_message,
                    elapsed_ms=elapsed_ms,
                    tools=tools,
                    requested_model=requested_model,
                )
                yield "start", {
                    "success": True,
                    "user_message": payload["user_message"],
                    "provider": payload["provider"],
                    "model": payload["model_name"],
                    "mode": payload.get("mode", payload.get("provider")),
                    "intent": payload["intent"],
                    "tools": payload["tools"],
                }
                for chunk in (re.findall(r"\S+\s*", answer) or [answer]):
                    yield "token", {"content": chunk}
                yield "done", {
                    "success": True,
                    "assistant_message": payload["assistant_message"],
                    "provider": payload["provider"],
                    "model": payload["model_name"],
                    "intent": payload["intent"],
                    "tools": payload["tools"],
                    "response_time_ms": payload["response_time_ms"],
                }
                return

            model_name = (
                explicit_ollama_model
                or current_app.config.get(
                    "OLLAMA_DEFAULT_MODEL", ollama_service.DEFAULT_MODEL
                )
                if provider == "ollama"
                else current_app.config.get("GEMINI_MODEL", "gemini-3.5-flash-lite")
            )

            # Build a tool-aware conversation: a system prompt that advertises
            # the registered tools, followed by the conversation history. The
            # backend registry remains the security authority: the model may
            # only suggest tools, and every suggestion is validated before
            # execution.
            from app.services.ai_function_calling import (
                AIFunctionCaller,
                build_tool_system_prompt,
            )

            system_prompt = build_tool_system_prompt()
            history_messages = [
                {"role": m.role, "content": m.content}
                for m in turn["history"]
            ]
            tool_aware_messages = [
                {"role": "system", "content": system_prompt},
                *history_messages,
            ]

            runtime = ProviderRuntime()
            effective_provider = provider
            stream_meta = {}

            def _generate_messages(msgs, mdl):
                """Non-streaming generation used to decide on tool calls."""
                nonlocal effective_provider
                response = runtime.generate_messages(
                    msgs,
                    provider=effective_provider,
                    model=mdl,
                    allow_fallback=allow_fallback,
                )
                if response.get("provider") == "ollama" and provider == "gemini":
                    effective_provider = "ollama"
                    stream_meta["provider"] = "ollama"
                    stream_meta["fallback_from"] = response.get(
                        "fallback_from"
                    )
                    stream_meta["fallback_reason"] = response.get(
                        "fallback_reason"
                    )
                return response

            def _stream_messages(msgs, mdl):
                """Stream text chunks for the final answer."""
                yield from runtime.stream_messages(
                    msgs,
                    provider=effective_provider,
                    model=mdl,
                    allow_fallback=allow_fallback,
                    state=stream_meta,
                )

            # Run the AI function calling loop synchronously so tool events
            # (running -> completed/failed) are resolved before the final
            # answer is streamed. Events are buffered and replayed below.
            pending_events = []

            def emit(event_name, payload):
                pending_events.append((event_name, payload))

            caller = AIFunctionCaller(
                generate_fn=_generate_messages,
                stream_fn=_stream_messages,
            )
            result = caller.run(
                messages=tool_aware_messages,
                model=model_name,
                user_id=user.id,
                conversation_id=conversation.id,
                emit=emit,
            )

            # Replay buffered tool events so the UI shows running/completed
            # states in real time as they occurred.
            for event_name, payload in pending_events:
                if event_name == "confirmation_required":
                    # Write actions need explicit approval; current tools are
                    # read-only, so reject and let the model answer directly.
                    yield "tool_error", {
                        "success": False,
                        "tool_name": payload.get("tool_name"),
                        "message": "Tool execution requires approval.",
                    }
                    continue
                yield event_name, payload

            if stream_meta.get("provider"):
                result = {
                    **result,
                    "provider": stream_meta["provider"],
                }
            if stream_meta.get("fallback_from"):
                result = {
                    **result,
                    "fallback_from": stream_meta["fallback_from"],
                    "fallback_reason": stream_meta.get("fallback_reason"),
                }

            if not result.get("success"):
                elapsed_ms = int((time.perf_counter() - started) * 1000)
                ConversationService.log_failure(
                    user.id, conversation_id, provider, elapsed_ms
                )
                partial_answer = (result.get("partial_answer") or "").strip()
                if partial_answer:
                    # Preserve tokens already delivered to the client; never
                    # regenerate or append a second partial stream.
                    try:
                        ConversationService.save_assistant(
                            conversation=turn["conversation"],
                            answer=partial_answer,
                            provider=result.get("provider", provider),
                            model_name=result.get("model", model_name),
                            elapsed_ms=elapsed_ms,
                        )
                    except Exception:  # pragma: no cover - defensive
                        pass
                if not any(
                    event_name == "error"
                    for event_name, _ in pending_events
                ):
                    yield "error", {
                        "success": False,
                        "message": result.get(
                            "message",
                            "Tool use could not produce an answer.",
                        ),
                        "partial": bool(partial_answer),
                    }
                return

            answer = (result.get("answer") or "").strip()
            if not answer:
                elapsed_ms = int((time.perf_counter() - started) * 1000)
                ConversationService.log_failure(
                    user.id, conversation_id, provider, elapsed_ms
                )
                yield "error", {
                    "success": False,
                    "message": "The AI provider returned an empty answer.",
                }
                return

            # The function-calling loop streams the final answer through
            # ``stream_fn`` and buffers those token events above. Only emit
            # fallback chunks when the loop produced no token events (for
            # example a provider returned text without a stream).
            if not any(
                event_name == "token" for event_name, _ in pending_events
            ):
                for chunk in (re.findall(r"\S+\s*", answer) or [answer]):
                    yield "token", {"content": chunk}

            elapsed_ms = int((time.perf_counter() - started) * 1000)
            assistant_message = ConversationService.save_assistant(
                conversation=turn["conversation"],
                answer=answer,
                provider=result.get("provider", provider),
                model_name=result.get("model", model_name),
                elapsed_ms=elapsed_ms,
            )
            payload = ResponseService.format(
                {
                    "provider": result.get("provider", provider),
                    "model": result.get("model", model_name),
                    "answer": answer,
                    "grounded": False,
                    "sources": [],
                    "classification": classification,
                    "tool_calls": result.get("tool_calls", []),
                },
                user_message=turn["user_message"],
                assistant_message=assistant_message,
                elapsed_ms=elapsed_ms,
                tools=result.get("tool_calls", []),
                requested_model=requested_model,
            )
            yield "done", {
                "success": True,
                "assistant_message": payload["assistant_message"],
                "provider": payload["provider"],
                "model": payload["model_name"],
                "intent": payload["intent"],
                "tools": payload["tools"],
                "tool_calls": payload["assistant_message"].get("tool_calls", []),
                "response_time_ms": payload["response_time_ms"],
            }

        return _generate_events()
