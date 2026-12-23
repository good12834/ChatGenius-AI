import json
import logging
import time
from datetime import datetime, timezone
from types import SimpleNamespace

from flask import Blueprint, request, jsonify, Response, stream_with_context
from flask_jwt_extended import jwt_required, get_jwt_identity

from app.extensions import db
from app.models import (
    User,
    Conversation,
    Message,
    AIModel,
    UsageLog,
    GenerationJob,
    UploadedFile,
    DocumentSession,
)
from app.services.ollama_service import (
    generate_response,
    DEFAULT_MODEL,
)
from app.services.generation_manager import (
    acquire_conversation,
    release_conversation,
    create_job,
    cancel_job,
    remove_job,
    stream_ollama,
    GenerationCancelledError,
)
from app.services.memory_service import build_context_messages
from app.services.retrieval_service import build_conversation_document_context

chat_bp = Blueprint(
    "chat",
    __name__,
    url_prefix="/api/chat"
)

logger = logging.getLogger(__name__)

UNIFIED_SELECTIONS = ("auto", "gemini", "cloud", "local", "ollama")


def _resolve_ollama_model(requested_model):
    """Legacy Ollama endpoints accept the unified assistant's selections."""
    if requested_model in UNIFIED_SELECTIONS:
        return DEFAULT_MODEL
    return requested_model


def get_current_user():
    try:
        user_id = int(get_jwt_identity())
    except (TypeError, ValueError):
        return None

    return db.session.get(User, user_id)


def _attach_files_to_conversation(user_id, conversation_id, file_ids):
    """Link user-owned uploaded files to a conversation via DocumentSession."""
    if not isinstance(file_ids, list) or not file_ids:
        return

    valid_ids = [fid for fid in file_ids if isinstance(fid, int) and not isinstance(fid, bool)]
    if not valid_ids:
        return

    files = UploadedFile.query.filter(
        UploadedFile.user_id == user_id,
        UploadedFile.id.in_(valid_ids),
    ).all()

    for f in files:
        exists = DocumentSession.query.filter_by(
            conversation_id=conversation_id,
            uploaded_file_id=f.id,
        ).first()
        if not exists:
            db.session.add(
                DocumentSession(
                    conversation_id=conversation_id,
                    uploaded_file_id=f.id,
                )
            )
    db.session.commit()


def _prepare_chat_turn(user, data):
    """Validate chat input, persist the user message, and build model context."""
    conversation_id = data.get("conversation_id")
    content = data.get("content")
    requested_model = data.get("model", DEFAULT_MODEL)
    file_ids = data.get("file_ids")

    if not isinstance(conversation_id, int) or isinstance(conversation_id, bool):
        return None, (jsonify({
            "success": False,
            "message": "A valid conversation_id is required"
        }), 400)

    if not isinstance(content, str) or not content.strip():
        return None, (jsonify({
            "success": False,
            "message": "Message content is required"
        }), 400)

    if len(content) > 50000:
        return None, (jsonify({
            "success": False,
            "message": "Message is too long"
        }), 400)

    if not isinstance(requested_model, str):
        return None, (jsonify({
            "success": False,
            "message": "Invalid model"
        }), 400)

    conversation = Conversation.query.filter_by(
        id=conversation_id,
        user_id=user.id
    ).first()

    if not conversation:
        return None, (jsonify({
            "success": False,
            "message": "Conversation not found"
        }), 404)

    ai_model = AIModel.query.filter_by(
        model_key=_resolve_ollama_model(requested_model),
        provider="ollama",
        is_active=True
    ).first()

    if not ai_model:
        return None, (jsonify({
            "success": False,
            "message": "Selected AI model is not available"
        }), 400)

    if file_ids:
        _attach_files_to_conversation(user.id, conversation.id, file_ids)

    user_message = Message(
        conversation_id=conversation.id,
        role="user",
        content=content.strip()
    )

    if conversation.title == "New Chat":
        conversation.title = content.strip()[:60]

    db.session.add(user_message)
    conversation.updated_at = datetime.now(timezone.utc)

    # Save the user's message even if Ollama is temporarily unavailable.
    db.session.commit()

    all_messages = (
        Message.query
        .filter_by(conversation_id=conversation.id)
        .order_by(Message.created_at.asc(), Message.id.asc())
        .all()
    )

    doc_context = build_conversation_document_context(
        conversation.id,
        content.strip(),
        user_id=user.id,
    )

    ollama_messages = build_context_messages(
        all_messages=all_messages,
        user_id=user.id,
        document_context=doc_context,
    )

    return {
        "conversation": conversation,
        "ai_model": ai_model,
        "user_message": user_message,
        "ollama_messages": ollama_messages,
    }, None


def _build_sse_response(
    *,
    user_id,
    conversation_id,
    model_id,
    model_key,
    ollama_messages,
    start_payload,
    replace_message_id=None,
    conversation_lock=None,
):
    """Stream Ollama tokens over SSE, track GenerationJob, and persist the result.

    The generation is cancelled when the user calls ``/stop/<generation_id>``
    or disconnects. Whatever was generated up to that point is saved as an
    ``interrupted`` assistant message so it survives a page refresh.
    """
    generation_id, cancel_event = create_job()

    job = GenerationJob(
        id=generation_id,
        user_id=user_id,
        conversation_id=conversation_id,
        model_name=model_key,
        status="running",
        started_at=datetime.now(timezone.utc),
    )

    try:
        db.session.add(job)
        db.session.commit()
    except Exception:
        db.session.rollback()
        remove_job(generation_id)
        release_conversation(conversation_lock)
        raise

    # A regeneration replaces an existing assistant message; tag its usage
    # separately from ordinary chat turns so usage can be told apart.
    usage_request_type = (
        "regenerate" if replace_message_id is not None else "chat"
    )

    full_start_payload = {
        **start_payload,
        "generation_id": generation_id,
        # Kept so older clients/tests that read job_id keep working.
        "job_id": generation_id,
    }

    def _mark_job(status, partial_text=None):
        tracked_job = db.session.get(GenerationJob, generation_id)
        if tracked_job:
            tracked_job.status = status
            tracked_job.partial_content = partial_text
            tracked_job.finished_at = datetime.now(timezone.utc)
        return tracked_job

    def _replace_old_assistant_message():
        if replace_message_id is None:
            return

        old_message = db.session.get(Message, replace_message_id)
        if old_message and old_message.conversation_id == conversation_id:
            db.session.delete(old_message)

    def _persist_interrupted(partial_text, elapsed_ms):
        """Save the partial answer and mark the generation cancelled."""
        _mark_job("cancelled", partial_text)

        if partial_text.strip():
            # A stopped regeneration should not leave the old answer next to
            # the partial replacement.
            _replace_old_assistant_message()

            db.session.add(Message(
                conversation_id=conversation_id,
                role="assistant",
                content=partial_text,
                model_name=model_key,
                response_time_ms=elapsed_ms,
                generation_status="interrupted",
            ))

        db.session.add(UsageLog(
            user_id=user_id,
            conversation_id=conversation_id,
            model_id=model_id,
            request_type=usage_request_type,
            status="cancelled",
            response_time_ms=elapsed_ms,
        ))

        conv = db.session.get(Conversation, conversation_id)
        if conv:
            conv.updated_at = datetime.now(timezone.utc)

        db.session.commit()

    @stream_with_context
    def generate():
        start_time = time.perf_counter()
        chunks = []

        def send_event(event_name, payload):
            return (
                f"event: {event_name}\n"
                f"data: {json.dumps(payload)}\n\n"
            )

        yield send_event("start", full_start_payload)

        try:
            for chunk in stream_ollama(
                messages=ollama_messages,
                model=model_key,
                temperature=0.7,
                cancel_event=cancel_event,
                generation_id=generation_id,
            ):
                chunks.append(chunk)
                yield send_event("token", {"content": chunk})

            elapsed_ms = int(
                (time.perf_counter() - start_time) * 1000
            )

            _replace_old_assistant_message()

            assistant_message = Message(
                conversation_id=conversation_id,
                role="assistant",
                content="".join(chunks),
                model_name=model_key,
                response_time_ms=elapsed_ms,
                generation_status="completed",
            )

            usage = UsageLog(
                user_id=user_id,
                conversation_id=conversation_id,
                model_id=model_id,
                request_type=usage_request_type,
                status="success",
                response_time_ms=elapsed_ms
            )

            conv = db.session.get(Conversation, conversation_id)
            if conv:
                conv.updated_at = datetime.now(timezone.utc)

            _mark_job("completed")

            db.session.add(assistant_message)
            db.session.add(usage)
            db.session.commit()

            done_payload = {
                "success": True,
                "generation_id": generation_id,
                "job_id": generation_id,
                "assistant_message": assistant_message.to_dict(),
                "response_time_ms": elapsed_ms
            }
            if replace_message_id is not None:
                done_payload["replaced_message_id"] = replace_message_id

            yield send_event("done", done_payload)

        except GenerationCancelledError:
            db.session.rollback()
            elapsed_ms = int((time.perf_counter() - start_time) * 1000)
            partial_text = "".join(chunks)

            try:
                _persist_interrupted(partial_text, elapsed_ms)
            except Exception:
                db.session.rollback()
                logger.exception(
                    "Could not save interrupted response for %s",
                    generation_id,
                )

            cancelled_payload = {
                "success": True,
                "stopped": True,
                "generation_id": generation_id,
                "job_id": generation_id,
                "partial_content": partial_text,
            }

            # "cancelled" is the Phase 7.3 event name; "stopped" is kept for
            # clients that were built against the earlier name.
            yield send_event("cancelled", cancelled_payload)
            yield send_event("stopped", cancelled_payload)

        except GeneratorExit:
            # The browser disconnected before the stream completed. Preserve
            # whatever was generated so far instead of losing the partial.
            cancel_event.set()
            elapsed_ms = int((time.perf_counter() - start_time) * 1000)
            partial_text = "".join(chunks)

            try:
                _persist_interrupted(partial_text, elapsed_ms)
            except Exception:
                db.session.rollback()
                logger.exception(
                    "Could not save interrupted response for %s",
                    generation_id,
                )

            raise

        except Exception as error:
            db.session.rollback()
            partial_text = "".join(chunks)
            logger.warning(
                "Ollama stream failed for generation %s (%s)",
                generation_id,
                type(error).__name__,
            )

            try:
                _mark_job("failed", partial_text)
                db.session.add(UsageLog(
                    user_id=user_id,
                    conversation_id=conversation_id,
                    model_id=model_id,
                    request_type=usage_request_type,
                    status="failed"
                ))
                db.session.commit()
            except Exception:
                db.session.rollback()
                logger.exception(
                    "Could not record failed generation %s",
                    generation_id,
                )

            failure = getattr(error, "failure", None)
            public_message = getattr(
                failure, "public_message", None
            ) or "AI streaming failed. Check Ollama."
            yield send_event("error", {
                "success": False,
                "generation_id": generation_id,
                "job_id": generation_id,
                "partial": bool(partial_text),
                "message": public_message,
            })

        finally:
            remove_job(generation_id)
            release_conversation(conversation_lock)

    return Response(
        generate(),
        mimetype="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no"
        }
    )


@chat_bp.route("/send", methods=["POST"])
@jwt_required()
def send_message():
    user = get_current_user()

    if not user or not user.is_active:
        return jsonify({
            "success": False,
            "message": "User not found or inactive"
        }), 401

    data = request.get_json(silent=True) or {}
    context, error_response = _prepare_chat_turn(user, data)
    if error_response:
        return error_response

    conversation = context["conversation"]
    ai_model = context["ai_model"]
    user_message = context["user_message"]
    ollama_messages = context["ollama_messages"]

    start_time = time.perf_counter()

    try:
        result = generate_response(
            messages=ollama_messages,
            model=ai_model.model_key,
            temperature=0.7
        )

        elapsed_ms = int(
            (time.perf_counter() - start_time) * 1000
        )

        assistant_message = Message(
            conversation_id=conversation.id,
            role="assistant",
            content=result["content"],
            model_name=result["model"],
            input_tokens=result["prompt_tokens"],
            output_tokens=result["completion_tokens"],
            response_time_ms=elapsed_ms
        )

        usage = UsageLog(
            user_id=user.id,
            conversation_id=conversation.id,
            model_id=ai_model.id,
            input_tokens=result["prompt_tokens"] or 0,
            output_tokens=result["completion_tokens"] or 0,
            request_type="chat",
            status="success",
            response_time_ms=elapsed_ms
        )

        conversation.updated_at = datetime.now(timezone.utc)

        db.session.add(assistant_message)
        db.session.add(usage)
        db.session.commit()

        return jsonify({
            "success": True,
            "user_message": user_message.to_dict(),
            "assistant_message": assistant_message.to_dict(),
            "model": ai_model.to_dict(),
            "response_time_ms": elapsed_ms
        }), 200

    except Exception:
        db.session.rollback()

        elapsed_ms = int(
            (time.perf_counter() - start_time) * 1000
        )

        db.session.add(UsageLog(
            user_id=user.id,
            conversation_id=conversation.id,
            model_id=ai_model.id,
            request_type="chat",
            status="failed",
            response_time_ms=elapsed_ms
        ))
        db.session.commit()

        return jsonify({
            "success": False,
            "message": (
                "AI service is currently unavailable. "
                "Check that Ollama is running and the selected model is installed."
            )
        }), 503


@chat_bp.route("/stream", methods=["POST"])
@jwt_required()
def stream_ai_response():
    """Stream AI response using Server-Sent Events (SSE)."""
    user = get_current_user()

    if not user or not user.is_active:
        return jsonify({
            "success": False,
            "message": "User not found or inactive"
        }), 401

    data = request.get_json(silent=True) or {}

    requested_conversation_id = data.get("conversation_id")
    conversation_lock = None

    if (
        isinstance(requested_conversation_id, int)
        and not isinstance(requested_conversation_id, bool)
    ):
        acquired, conversation_lock = acquire_conversation(
            requested_conversation_id
        )
        if not acquired:
            return jsonify({
                "success": False,
                "message": (
                    "A response is already being generated in this "
                    "conversation"
                )
            }), 409

    try:
        context, error_response = _prepare_chat_turn(user, data)
        if error_response:
            return error_response

        conversation = context["conversation"]
        ai_model = context["ai_model"]
        user_message = context["user_message"]
        ollama_messages = context["ollama_messages"]

        response = _build_sse_response(
            user_id=user.id,
            conversation_id=conversation.id,
            model_id=ai_model.id,
            model_key=ai_model.model_key,
            ollama_messages=ollama_messages,
            start_payload={
                "success": True,
                "user_message": user_message.to_dict(),
                "model": ai_model.to_dict()
            },
            conversation_lock=conversation_lock,
        )

        # The generator now owns the lock and releases it when it finishes.
        conversation_lock = None
        return response
    finally:
        if conversation_lock is not None:
            release_conversation(conversation_lock)


def _regenerate_non_stream(
    *,
    user,
    conversation,
    ai_model,
    ollama_messages,
    replace_message_id,
):
    """Opt-in non-streaming regeneration used by API/curl callers."""
    start_time = time.perf_counter()

    try:
        result = generate_response(
            messages=ollama_messages,
            model=ai_model.model_key,
            temperature=0.7
        )

        elapsed_ms = int(
            (time.perf_counter() - start_time) * 1000
        )

        if replace_message_id is not None:
            old_message = db.session.get(Message, replace_message_id)
            if (
                old_message
                and old_message.conversation_id == conversation.id
            ):
                db.session.delete(old_message)

        assistant_message = Message(
            conversation_id=conversation.id,
            role="assistant",
            content=result["content"],
            model_name=result["model"],
            input_tokens=result["prompt_tokens"],
            output_tokens=result["completion_tokens"],
            response_time_ms=elapsed_ms,
            generation_status="completed",
        )

        usage = UsageLog(
            user_id=user.id,
            conversation_id=conversation.id,
            model_id=ai_model.id,
            input_tokens=result["prompt_tokens"] or 0,
            output_tokens=result["completion_tokens"] or 0,
            request_type="regenerate",
            status="success",
            response_time_ms=elapsed_ms
        )

        conversation.updated_at = datetime.now(timezone.utc)

        db.session.add(assistant_message)
        db.session.add(usage)
        db.session.commit()

        payload = {
            "success": True,
            "message": "Response regenerated successfully",
            "assistant_message": assistant_message.to_dict(),
            "model": ai_model.model_key,
            "response_time_ms": elapsed_ms
        }
        if replace_message_id is not None:
            payload["replaced_message_id"] = replace_message_id

        return jsonify(payload), 200

    except Exception:
        db.session.rollback()

        elapsed_ms = int(
            (time.perf_counter() - start_time) * 1000
        )

        try:
            db.session.add(UsageLog(
                user_id=user.id,
                conversation_id=conversation.id,
                model_id=ai_model.id,
                request_type="regenerate",
                status="failed",
                response_time_ms=elapsed_ms
            ))
            db.session.commit()
        except Exception:
            db.session.rollback()

        return jsonify({
            "success": False,
            "message": (
                "AI service is currently unavailable. "
                "Check that Ollama is running and the selected "
                "model is installed."
            )
        }), 503


@chat_bp.route("/regenerate", methods=["POST"])
@jwt_required()
def regenerate_ai_response():
    """Regenerate the latest assistant response or respond to the latest user prompt."""
    user = get_current_user()

    if not user or not user.is_active:
        return jsonify({
            "success": False,
            "message": "User not found or inactive"
        }), 401

    data = request.get_json(silent=True) or {}
    conversation_id = data.get("conversation_id")
    requested_model = data.get("model", DEFAULT_MODEL)

    if not isinstance(conversation_id, int) or isinstance(conversation_id, bool):
        return jsonify({
            "success": False,
            "message": "A valid conversation_id is required"
        }), 400

    if not isinstance(requested_model, str):
        return jsonify({
            "success": False,
            "message": "Invalid model"
        }), 400

    conversation = Conversation.query.filter_by(
        id=conversation_id,
        user_id=user.id
    ).first()

    if not conversation:
        return jsonify({
            "success": False,
            "message": "Conversation not found"
        }), 404

    ai_model = AIModel.query.filter_by(
        model_key=_resolve_ollama_model(requested_model),
        provider="ollama",
        is_active=True
    ).first()

    if not ai_model:
        return jsonify({
            "success": False,
            "message": "Selected AI model is not available"
        }), 400

    all_messages = (
        Message.query
        .filter_by(conversation_id=conversation.id)
        .order_by(Message.created_at.asc(), Message.id.asc())
        .all()
    )

    if not all_messages:
        return jsonify({
            "success": False,
            "message": "No messages found to regenerate"
        }), 400

    replace_message_id = None
    if (
        len(all_messages) >= 2
        and all_messages[-1].role == "assistant"
        and all_messages[-2].role == "user"
    ):
        replace_message_id = all_messages[-1].id
        history = all_messages[:-1]
    elif all_messages[-1].role == "user":
        history = all_messages
    else:
        return jsonify({
            "success": False,
            "message": "No user prompt available to regenerate from"
        }), 400

    last_user_prompt = history[-1].content
    doc_context = build_conversation_document_context(
        conversation.id,
        last_user_prompt,
        user_id=user.id,
    )
    ollama_messages = build_context_messages(
        all_messages=history,
        user_id=user.id,
        document_context=doc_context,
    )

    # Opt-in non-streaming mode (Phase 7.1): callers such as curl tests can
    # send {"stream": false} to get a single JSON response instead of the
    # default SSE stream used by the web UI. Either way the latest user
    # message is reused (never re-inserted) and the previous assistant
    # message is replaced only after Ollama succeeds.
    if data.get("stream") is False:
        acquired, conversation_lock = acquire_conversation(conversation.id)
        if not acquired:
            return jsonify({
                "success": False,
                "message": (
                    "A response is already being generated in this "
                    "conversation"
                )
            }), 409

        try:
            return _regenerate_non_stream(
                user=user,
                conversation=conversation,
                ai_model=ai_model,
                ollama_messages=ollama_messages,
                replace_message_id=replace_message_id,
            )
        finally:
            release_conversation(conversation_lock)

    acquired, conversation_lock = acquire_conversation(conversation.id)
    if not acquired:
        return jsonify({
            "success": False,
            "message": (
                "A response is already being generated in this "
                "conversation"
            )
        }), 409

    start_payload = {
        "success": True,
        "model": ai_model.to_dict(),
    }
    if replace_message_id is not None:
        start_payload["replaced_message_id"] = replace_message_id

    try:
        response = _build_sse_response(
            user_id=user.id,
            conversation_id=conversation.id,
            model_id=ai_model.id,
            model_key=ai_model.model_key,
            ollama_messages=ollama_messages,
            start_payload=start_payload,
            replace_message_id=replace_message_id,
            conversation_lock=conversation_lock,
        )
    except Exception:
        release_conversation(conversation_lock)
        raise

    return response


@chat_bp.route("/messages/<int:message_id>", methods=["PATCH"])
@jwt_required()
def edit_and_resend_message(message_id):
    """Edit a user message and regenerate the assistant response.

    Messages after the edited message are removed only after Ollama
    successfully generates the replacement response, so a failed
    generation leaves the original conversation untouched.
    """
    user = get_current_user()

    if not user or not user.is_active:
        return jsonify({
            "success": False,
            "message": "User not found or inactive"
        }), 401

    data = request.get_json(silent=True) or {}
    new_content = data.get("content", "")
    requested_model = data.get("model") or DEFAULT_MODEL

    if not isinstance(new_content, str) or not new_content.strip():
        return jsonify({
            "success": False,
            "message": "Message content is required"
        }), 400

    new_content = new_content.strip()

    if len(new_content) > 20000:
        return jsonify({
            "success": False,
            "message": "Message cannot exceed 20,000 characters"
        }), 400

    if not isinstance(requested_model, str):
        return jsonify({
            "success": False,
            "message": "Invalid model"
        }), 400

    target_message = db.session.get(Message, message_id)
    if not target_message:
        return jsonify({
            "success": False,
            "message": "Message not found"
        }), 404

    conversation = Conversation.query.filter_by(
        id=target_message.conversation_id,
        user_id=user.id
    ).first()

    if not conversation:
        return jsonify({
            "success": False,
            "message": "Conversation not found"
        }), 404

    if target_message.role != "user":
        return jsonify({
            "success": False,
            "message": "Only user messages can be edited"
        }), 400

    ai_model = AIModel.query.filter_by(
        model_key=_resolve_ollama_model(requested_model),
        provider="ollama",
        is_active=True
    ).first()

    if not ai_model:
        return jsonify({
            "success": False,
            "message": "Selected AI model is not available"
        }), 400

    # History is everything up to and including the edited message. The
    # edited content is applied in memory only; it is persisted together
    # with the new assistant response after Ollama succeeds.
    history = (
        Message.query
        .filter_by(conversation_id=conversation.id)
        .filter(Message.id <= target_message.id)
        .order_by(Message.created_at.asc(), Message.id.asc())
        .all()
    )

    # Use an in-memory stand-in for the edited turn so the ORM object is not
    # modified (and therefore not flushed) before Ollama succeeds.
    prompt_history = [
        SimpleNamespace(role=item.role, content=new_content)
        if item.id == target_message.id
        else item
        for item in history
    ]

    doc_context = build_conversation_document_context(
        conversation.id,
        new_content,
        user_id=user.id,
    )
    ollama_messages = build_context_messages(
        all_messages=prompt_history,
        user_id=user.id,
        document_context=doc_context,
    )

    start_time = time.perf_counter()

    try:
        result = generate_response(
            messages=ollama_messages,
            model=ai_model.model_key,
            temperature=0.7
        )
    except Exception as error:
        db.session.rollback()
        logger.warning(
            "Ollama failed while editing message %s (%s)",
            message_id,
            type(error).__name__,
        )

        elapsed_ms = int(
            (time.perf_counter() - start_time) * 1000
        )

        try:
            db.session.add(UsageLog(
                user_id=user.id,
                conversation_id=conversation.id,
                model_id=ai_model.id,
                request_type="edit",
                status="failed",
                response_time_ms=elapsed_ms
            ))
            db.session.commit()
        except Exception:
            db.session.rollback()

        return jsonify({
            "success": False,
            "message": (
                "AI service is currently unavailable. "
                "Check that Ollama is running and the selected "
                "model is installed."
            )
        }), 503

    elapsed_ms = int(
        (time.perf_counter() - start_time) * 1000
    )

    try:
        # Remove messages that came after the edited one: they were answers
        # (and follow-up turns) based on the outdated question.
        Message.query.filter(
            Message.conversation_id == conversation.id,
            Message.id > target_message.id,
        ).delete(synchronize_session=False)

        target_message.content = new_content

        assistant_message = Message(
            conversation_id=conversation.id,
            role="assistant",
            content=result["content"],
            model_name=result["model"],
            input_tokens=result["prompt_tokens"],
            output_tokens=result["completion_tokens"],
            response_time_ms=elapsed_ms
        )

        usage = UsageLog(
            user_id=user.id,
            conversation_id=conversation.id,
            model_id=ai_model.id,
            input_tokens=result["prompt_tokens"] or 0,
            output_tokens=result["completion_tokens"] or 0,
            request_type="edit",
            status="success",
            response_time_ms=elapsed_ms
        )

        conversation.updated_at = datetime.now(timezone.utc)

        db.session.add(assistant_message)
        db.session.add(usage)
        db.session.commit()

    except Exception:
        db.session.rollback()
        logger.exception("Could not save edited message %s", message_id)
        return jsonify({
            "success": False,
            "message": "Could not save the edited message"
        }), 500

    return jsonify({
        "success": True,
        "message": "Message edited and response regenerated successfully",
        "user_message": target_message.to_dict(),
        "assistant_message": assistant_message.to_dict(),
        "model": ai_model.model_key,
        "response_time_ms": elapsed_ms
    }), 200


@chat_bp.route("/stop/<generation_id>", methods=["POST"])
@jwt_required()
def stop_generation(generation_id):
    """Request cancellation of an active Ollama generation."""
    user = get_current_user()

    if not user or not user.is_active:
        return jsonify({
            "success": False,
            "message": "User not found or inactive"
        }), 401

    job = GenerationJob.query.filter_by(
        id=generation_id,
        user_id=user.id
    ).first()

    if not job:
        return jsonify({
            "success": False,
            "message": "Generation not found"
        }), 404

    if job.status != "running":
        return jsonify({
            "success": False,
            "message": f"Generation is already {job.status}"
        }), 409

    if not cancel_job(generation_id):
        return jsonify({
            "success": False,
            "message": "Generation is not active on this server"
        }), 409

    # The streaming generator observes the cancel event, saves any partial
    # answer, and marks the job as cancelled.
    return jsonify({
        "success": True,
        "message": "Stop request received",
        "generation_id": generation_id
    }), 200


@chat_bp.route("/models", methods=["GET"])
@jwt_required()
def list_ai_models():
    """Return active Ollama models configured in the database."""
    user = get_current_user()

    if not user or not user.is_active:
        return jsonify({
            "success": False,
            "message": "User not found or inactive"
        }), 401

    models = AIModel.query.filter_by(
        provider="ollama",
        is_active=True
    ).all()

    return jsonify({
        "success": True,
        "models": [model.to_dict() for model in models]
    }), 200
