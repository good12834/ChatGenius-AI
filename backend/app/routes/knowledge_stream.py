import json
import logging
from datetime import datetime, timezone

from flask import (
    Blueprint,
    request,
    jsonify,
    Response,
    current_app,
    stream_with_context,
)
from flask_jwt_extended import jwt_required, get_jwt_identity

from app.extensions import db
from app.models import (
    User,
    KnowledgeBase,
    KnowledgeChatSession,
    KnowledgeChatMessage,
    AIModel,
)
from app.services.retrieval_service import search_knowledge_base_advanced
from app.services.ollama_service import stream_response, DEFAULT_MODEL
from app.services.knowledge_chat_service import (
    build_context_sections,
    build_sources,
    build_system_prompt,
    load_source_files,
    maybe_title_session,
    save_message,
)

knowledge_stream_bp = Blueprint(
    "knowledge_stream",
    __name__,
    url_prefix="/api/knowledge-bases"
)

logger = logging.getLogger(__name__)


def sse_event(event_name, payload):
    return (
        f"event: {event_name}\n"
        f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"
    )


@knowledge_stream_bp.post("/<int:collection_id>/stream")
@jwt_required()
def stream_knowledge_answer(collection_id):
    try:
        user_id = int(get_jwt_identity())
    except (TypeError, ValueError):
        return jsonify({
            "success": False,
            "message": "Authentication required."
        }), 401

    user = db.session.get(User, user_id)
    if not user or not user.is_active:
        return jsonify({
            "success": False,
            "message": "User not found or inactive."
        }), 401

    data = request.get_json(silent=True) or {}
    session_id = data.get("session_id")
    question = data.get("question")
    model_key = data.get("model", DEFAULT_MODEL)

    if not isinstance(question, str) or not question.strip():
        return jsonify({
            "success": False,
            "message": "Question is required."
        }), 400

    question = question.strip()
    if len(question) > 5000:
        return jsonify({
            "success": False,
            "message": "The question is too long."
        }), 400

    if not isinstance(model_key, str) or not model_key.strip():
        return jsonify({
            "success": False,
            "message": "Invalid model."
        }), 400

    collection = KnowledgeBase.query.filter_by(
        id=collection_id,
        user_id=user.id
    ).first()
    if not collection:
        return jsonify({
            "success": False,
            "message": "Knowledge base not found."
        }), 404

    if session_id is not None:
        if not isinstance(session_id, int) or isinstance(session_id, bool):
            return jsonify({
                "success": False,
                "message": "Invalid session ID."
            }), 400

        session = KnowledgeChatSession.query.filter_by(
            id=session_id,
            knowledge_base_id=collection.id,
            user_id=user.id
        ).first()
        if not session:
            return jsonify({
                "success": False,
                "message": "Chat session not found."
            }), 404
    else:
        session = KnowledgeChatSession(
            user_id=user.id,
            knowledge_base_id=collection.id,
            title="New chat"
        )
        db.session.add(session)
        db.session.commit()

    ai_model = AIModel.query.filter_by(
        model_key=model_key,
        provider="ollama",
        is_active=True
    ).first()
    if not ai_model:
        return jsonify({
            "success": False,
            "message": "Selected AI model is not available."
        }), 400

    try:
        results = search_knowledge_base_advanced(
            knowledge_base_id=collection.id,
            user_id=user.id,
            question=question,
        )
    except Exception:
        logger.exception(
            "Knowledge base search failed for collection %s",
            collection.id,
        )
        return jsonify({
            "success": False,
            "message": (
                "Could not search this knowledge base. Check that Ollama "
                "and the embedding model are available."
            )
        }), 503

    if not results:
        return jsonify({
            "success": False,
            "message": (
                "No relevant indexed text was found. Make sure the "
                "documents in this knowledge base have been processed."
            )
        }), 400

    files_by_id = load_source_files(results)
    context_sections = build_context_sections(results, files_by_id)
    sources = build_sources(results, files_by_id)

    messages = [
        {
            "role": "system",
            "content": build_system_prompt(context_sections),
        },
        {
            "role": "user",
            "content": question,
        },
    ]

    maybe_title_session(session, question)
    user_message = save_message(session, "user", question)

    # Capture everything the streaming generator needs as plain values.
    # SQLAlchemy expires ORM instances on commit, and the request-scoped
    # session may already be gone by the time the stream is consumed.
    app = current_app._get_current_object()
    session_id_value = session.id
    model_name = ai_model.model_key
    session_payload = session.to_dict()
    user_message_payload = user_message.to_dict()
    collection_id_value = collection.id

    def persist_message(role, content, with_sources=None):
        """Save a message using a fresh context/session inside the stream."""
        with app.app_context():
            try:
                session_row = db.session.get(
                    KnowledgeChatSession,
                    session_id_value
                )
                if session_row is None:
                    return None

                message = KnowledgeChatMessage(
                    session_id=session_row.id,
                    role=role,
                    content=content,
                    model_name=model_name,
                    sources=with_sources,
                )
                db.session.add(message)
                session_row.updated_at = datetime.now(timezone.utc)
                db.session.commit()

                return message.to_dict()
            except Exception:
                db.session.rollback()
                logger.exception("Could not persist knowledge chat message")
                return None
            finally:
                db.session.remove()

    def save_partial(parts):
        partial = "".join(parts).strip()
        if not partial:
            return None
        return persist_message("assistant", partial, sources)

    def generate():
        parts = []

        yield sse_event("start", {
            "session_id": session_id_value,
            "session": session_payload,
            "user_message": user_message_payload,
        })

        try:
            for token in stream_response(
                messages=messages,
                model=model_name,
                temperature=0.2,
            ):
                parts.append(token)
                yield sse_event("token", {"content": token})
        except GeneratorExit:
            # The browser stopped reading the stream. Persist what was
            # generated so far, then let the generator close.
            save_partial(parts)
            raise
        except Exception:
            logger.exception(
                "Knowledge streaming failed for collection %s",
                collection_id_value,
            )
            save_partial(parts)
            yield sse_event("error", {
                "message": "AI streaming failed. Check that Ollama is running."
            })
            return

        answer = "".join(parts).strip()
        assistant_payload = persist_message(
            "assistant",
            answer or "(No answer was generated.)",
            sources,
        )

        if not assistant_payload:
            yield sse_event("error", {
                "message": "The answer could not be saved."
            })
            return

        yield sse_event("done", {
            "message": assistant_payload,
            "sources": sources,
            "session": session_payload,
        })

    return Response(
        stream_with_context(generate()),
        mimetype="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )
