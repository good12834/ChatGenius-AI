import logging
import re
import time

from flask import current_app

from app.agents.ai_router import UnifiedAIRouter
from app.agents.query_classifier import QueryClassifier
from app.services import ollama_service
from app.services.conversation_service import ConversationService
from app.services.gemini_service import GeminiService
from app.services.response_service import ResponseService
from app.services.tool_registry import ToolRegistry

logger = logging.getLogger(__name__)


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
        started = time.perf_counter()

        turn = ConversationService.prepare(
            user, conversation_id, message, file_ids
        )

        previous = turn["history"][:-1]
        document_context = turn["document_context"] or ""
        context = ConversationService.build_context(
            previous, document_context
        ) if (previous or document_context) else None

        classification = (
            {"provider": "gemini" if requested_model in ("gemini", "cloud")
             else "ollama"}
        )

        try:
            result = UnifiedAIRouter.generate(
                message, requested_model, context=context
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
        started = time.perf_counter()
        turn = ConversationService.prepare(
            user, conversation_id, message, file_ids
        )

        previous = turn["history"][:-1]
        document_context = turn["document_context"] or ""
        context = ConversationService.build_context(
            previous, document_context
        ) if (previous or document_context) else None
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
            provider = classification["provider"]
            intent = classification.get("intent")

            if classification.get("web_search"):
                try:
                    result = UnifiedAIRouter.generate(
                        message, requested_model, context=context
                    )
                except Exception as error:
                    elapsed_ms = int((time.perf_counter() - started) * 1000)
                    ConversationService.log_failure(
                        user.id, conversation_id, provider, elapsed_ms
                    )
                    logger.exception("Unified streaming search failed")
                    yield "error", {
                        "success": False,
                        "message": str(error),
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

            if provider == "ollama":
                model_name = (
                    explicit_ollama_model
                    or current_app.config.get(
                        "OLLAMA_DEFAULT_MODEL", ollama_service.DEFAULT_MODEL
                    )
                )
            else:
                model_name = current_app.config.get(
                    "GEMINI_MODEL", "gemini-3.5-flash-lite"
                )

            tools = ToolRegistry.used(
                classification,
                {"provider": provider, "grounded": False, "research_mode": False},
                has_documents=has_docs,
                has_history=has_history,
            )

            yield "start", {
                "success": True,
                "user_message": user_msg_dict,
                "provider": provider,
                "model": model_name,
                "mode": mapped_mode,
                "intent": intent,
                "tools": tools,
            }

            chunks = []
            used_model = model_name
            try:
                if provider == "ollama":
                    for token in ollama_service.stream_response(
                        messages=[{"role": "user", "content": request_prompt}],
                        model=model_name,
                    ):
                        chunks.append(token)
                        yield "token", {"content": token}
                else:
                    for active_model, token in GeminiService.stream_response(
                        request_prompt
                    ):
                        used_model = active_model
                        chunks.append(token)
                        yield "token", {"content": token}
            except Exception:
                elapsed_ms = int((time.perf_counter() - started) * 1000)
                ConversationService.log_failure(
                    user.id, conversation_id, provider, elapsed_ms
                )
                logger.exception("Unified token streaming failed")
                yield "error", {
                    "success": False,
                    "message": (
                        "The AI provider could not answer. Check that Ollama is "
                        "running and the Gemini API key is configured."
                    ),
                }
                return

            answer = "".join(chunks).strip()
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

            elapsed_ms = int((time.perf_counter() - started) * 1000)
            assistant_message = ConversationService.save_assistant(
                conversation=turn["conversation"],
                answer=answer,
                provider=provider,
                model_name=used_model,
                elapsed_ms=elapsed_ms,
            )
            payload = ResponseService.format(
                {
                    "provider": provider,
                    "model": used_model,
                    "answer": answer,
                    "grounded": False,
                    "sources": [],
                    "classification": classification,
                },
                user_message=turn["user_message"],
                assistant_message=assistant_message,
                elapsed_ms=elapsed_ms,
                tools=tools,
                requested_model=requested_model,
            )
            yield "done", {
                "success": True,
                "assistant_message": payload["assistant_message"],
                "provider": payload["provider"],
                "model": payload["model_name"],
                "intent": payload["intent"],
                "tools": payload["tools"],
                "response_time_ms": payload["response_time_ms"],
            }

        return _generate_events()
