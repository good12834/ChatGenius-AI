import logging

from flask import Blueprint, request, jsonify
from flask_jwt_extended import jwt_required, get_jwt_identity

from app.extensions import db
from app.models import User, KnowledgeBase, AIModel, UploadedFile
from app.services.knowledge_qa_service import answer_knowledge_question
from app.services.ollama_service import DEFAULT_MODEL

knowledge_chat_bp = Blueprint(
    "knowledge_chat",
    __name__,
    url_prefix="/api/knowledge-bases"
)

logger = logging.getLogger(__name__)


@knowledge_chat_bp.post("/<int:collection_id>/ask")
@jwt_required()
def ask_knowledge_base(collection_id):
    """Answer a question about a knowledge base and save the exchange.

    This is the single authoritative non-streaming ``/ask`` endpoint; it
    replaces the earlier version that did not persist chat history.
    """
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
    question = data.get("question")
    model_key = data.get("model", DEFAULT_MODEL)
    session_id = data.get("session_id")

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

    ready_documents = (
        UploadedFile.query
        .filter_by(
            knowledge_base_id=collection.id,
            user_id=user.id,
            status="ready"
        )
        .count()
    )
    if ready_documents == 0:
        return jsonify({
            "success": False,
            "message": (
                "This knowledge base has no processed documents yet. "
                "Add a document and process it first."
            )
        }), 409

    try:
        result = answer_knowledge_question(
            knowledge_base_id=collection.id,
            user_id=user.id,
            question=question,
            session_id=session_id,
            model=ai_model.model_key,
        )
    except LookupError as error:
        return jsonify({
            "success": False,
            "message": str(error)
        }), 404
    except ValueError as error:
        return jsonify({
            "success": False,
            "message": str(error)
        }), 400
    except Exception:
        logger.exception(
            "Knowledge question answering failed for collection %s",
            collection.id,
        )
        return jsonify({
            "success": False,
            "message": (
                "Could not answer this question. Check that Ollama and the "
                "embedding model are available."
            )
        }), 503

    return jsonify({
        "success": True,
        "knowledge_base": collection.to_dict(),
        "question": question,
        "session_id": result["session_id"],
        "answer": result["answer"],
        "sources": result["sources"],
        "has_evidence": result["has_evidence"],
        "model": result["model"],
    }), 200
