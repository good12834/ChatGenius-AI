import json
import time
import uuid
from datetime import datetime, timezone

from flask import Blueprint, request, jsonify, Response, stream_with_context
from flask_jwt_extended import jwt_required, get_jwt_identity

from extensions import db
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
    stream_response,
    cancel_stream_job,
    GenerationCancelledError,
)
from app.services.memory_service import build_context_messages
from app.services.retrieval_service import build_conversation_document_context

chat_bp = Blueprint(
    "chat",
    __name__,
    url_prefix="/api/chat"
)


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
        model_key=requested_model,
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
):
    """Stream Ollama tokens over SSE, track GenerationJob, and persist final message."""
    job_id = str(uuid.uuid4())
    job = GenerationJob(
        id=job_id,
        user_id=user_id,
        conversation_id=conversation_id,
        model_key=model_key,
        status="running",
    )
    db.session.add(job)
    db.session.commit()

    full_start_payload = {
        **start_payload,
        "job_id": job_id,
    }

    @stream_with_context
    def generate():
        start_time = time.perf_counter()
        chunks = []

        yield (
            "event: start\n"
            + "data: "
            + json.dumps(full_start_payload)
            + "\n\n"
        )

        try:
            for chunk in stream_response(
                messages=ollama_messages,
                model=model_key,
                temperature=0.7,
                job_id=job_id,
            ):
                chunks.append(chunk)
                yield (
                    "event: token\n"
                    + "data: "
                    + json.dumps({"content": chunk})
                    + "\n\n"
                )

            elapsed_ms = int(
                (time.perf_counter() - start_time) * 1000
            )

            if replace_message_id is not None:
                old_message = db.session.get(Message, replace_message_id)
                if old_message and old_message.conversation_id == conversation_id:
                    db.session.delete(old_message)

            assistant_message = Message(
                conversation_id=conversation_id,
                role="assistant",
                content="".join(chunks),
                model_name=model_key,
                response_time_ms=elapsed_ms
            )

            usage = UsageLog(
                user_id=user_id,
                conversation_id=conversation_id,
                model_id=model_id,
                request_type="chat",
                status="success",
                response_time_ms=elapsed_ms
            )

            conv = db.session.get(Conversation, conversation_id)
            if conv:
                conv.updated_at = datetime.now(timezone.utc)

            tracked_job = db.session.get(GenerationJob, job_id)
            if tracked_job:
                tracked_job.status = "completed"
                tracked_job.updated_at = datetime.now(timezone.utc)

            db.session.add(assistant_message)
            db.session.add(usage)
            db.session.commit()

            done_payload = {
                "success": True,
                "job_id": job_id,
                "assistant_message": assistant_message.to_dict(),
                "response_time_ms": elapsed_ms
            }
            if replace_message_id is not None:
                done_payload["replaced_message_id"] = replace_message_id

            yield (
                "event: done\n"
                + "data: "
                + json.dumps(done_payload)
                + "\n\n"
            )

        except GenerationCancelledError:
            db.session.rollback()
            elapsed_ms = int((time.perf_counter() - start_time) * 1000)
            partial_text = "".join(chunks)

            tracked_job = db.session.get(GenerationJob, job_id)
            if tracked_job:
                tracked_job.status = "cancelled"
                tracked_job.partial_content = partial_text
                tracked_job.updated_at = datetime.now(timezone.utc)

            db.session.add(UsageLog(
                user_id=user_id,
                conversation_id=conversation_id,
                model_id=model_id,
                request_type="chat",
                status="cancelled",
                response_time_ms=elapsed_ms,
            ))
            db.session.commit()

            yield (
                "event: stopped\n"
                + "data: "
                + json.dumps({
                    "success": True,
                    "stopped": True,
                    "job_id": job_id,
                    "partial_content": partial_text,
                })
                + "\n\n"
            )

        except Exception:
            db.session.rollback()

            tracked_job = db.session.get(GenerationJob, job_id)
            if tracked_job:
                tracked_job.status = "failed"
                tracked_job.partial_content = "".join(chunks)
                tracked_job.updated_at = datetime.now(timezone.utc)

            db.session.add(UsageLog(
                user_id=user_id,
                conversation_id=conversation_id,
                model_id=model_id,
                request_type="chat",
                status="failed"
            ))
            db.session.commit()

            yield (
                "event: error\n"
                + "data: "
                + json.dumps({
                    "success": False,
                    "job_id": job_id,
                    "message": "AI streaming failed. Check Ollama."
                })
                + "\n\n"
            )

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
    context, error_response = _prepare_chat_turn(user, data)
    if error_response:
        return error_response

    conversation = context["conversation"]
    ai_model = context["ai_model"]
    user_message = context["user_message"]
    ollama_messages = context["ollama_messages"]

    return _build_sse_response(
        user_id=user.id,
        conversation_id=conversation.id,
        model_id=ai_model.id,
        model_key=ai_model.model_key,
        ollama_messages=ollama_messages,
        start_payload={
            "success": True,
            "user_message": user_message.to_dict(),
            "model": ai_model.to_dict()
        }
    )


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
        model_key=requested_model,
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
    )
    ollama_messages = build_context_messages(
        all_messages=history,
        user_id=user.id,
        document_context=doc_context,
    )

    start_payload = {
        "success": True,
        "model": ai_model.to_dict(),
    }
    if replace_message_id is not None:
        start_payload["replaced_message_id"] = replace_message_id

    return _build_sse_response(
        user_id=user.id,
        conversation_id=conversation.id,
        model_id=ai_model.id,
        model_key=ai_model.model_key,
        ollama_messages=ollama_messages,
        start_payload=start_payload,
        replace_message_id=replace_message_id,
    )


@chat_bp.route("/messages/<int:message_id>", methods=["PATCH"])
@jwt_required()
def edit_user_message(message_id):
    """Edit an earlier user message and remove subsequent messages so the turn can be re-asked."""
    user = get_current_user()

    if not user or not user.is_active:
        return jsonify({
            "success": False,
            "message": "User not found or inactive"
        }), 401

    message = db.session.get(Message, message_id)
    if not message:
        return jsonify({
            "success": False,
            "message": "Message not found"
        }), 404

    conversation = Conversation.query.filter_by(
        id=message.conversation_id,
        user_id=user.id
    ).first()

    if not conversation:
        return jsonify({
            "success": False,
            "message": "Conversation not found"
        }), 404

    if message.role != "user":
        return jsonify({
            "success": False,
            "message": "Only user messages can be edited"
        }), 400

    data = request.get_json(silent=True) or {}
    content = data.get("content")

    if not isinstance(content, str) or not content.strip():
        return jsonify({
            "success": False,
            "message": "Message content is required"
        }), 400

    if len(content) > 50000:
        return jsonify({
            "success": False,
            "message": "Message is too long"
        }), 400

    message.content = content.strip()

    # Remove messages after the edited turn so conversation history stays consistent.
    Message.query.filter(
        Message.conversation_id == conversation.id,
        Message.id > message.id,
    ).delete(synchronize_session=False)

    conversation.updated_at = datetime.now(timezone.utc)
    db.session.commit()

    remaining = (
        Message.query
        .filter_by(conversation_id=conversation.id)
        .order_by(Message.created_at.asc(), Message.id.asc())
        .all()
    )

    return jsonify({
        "success": True,
        "message": message.to_dict(),
        "messages": [m.to_dict() for m in remaining],
    }), 200


@chat_bp.route("/stop/<job_id>", methods=["POST"])
@jwt_required()
def stop_generation(job_id):
    """Cancel an active Ollama streaming job on the backend."""
    user = get_current_user()

    if not user or not user.is_active:
        return jsonify({
            "success": False,
            "message": "User not found or inactive"
        }), 401

    job = GenerationJob.query.filter_by(
        id=job_id,
        user_id=user.id
    ).first()

    if not job:
        return jsonify({
            "success": False,
            "message": "Generation job not found"
        }), 404

    cancelled_active = cancel_stream_job(job_id)

    if job.status == "running":
        job.status = "cancelled"
        job.updated_at = datetime.now(timezone.utc)
        db.session.commit()

    return jsonify({
        "success": True,
        "cancelled_stream": cancelled_active,
        "job": job.to_dict(),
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
