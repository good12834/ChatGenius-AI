from flask import Blueprint, request, jsonify
from flask_jwt_extended import jwt_required, get_jwt_identity

from app.extensions import db
from app.models import User, UploadedFile, AIModel, Conversation, DocumentSession
from app.services.retrieval_service import search_document_chunks
from app.services.ollama_service import generate_response, DEFAULT_MODEL

documents_bp = Blueprint(
    "documents",
    __name__,
    url_prefix="/api/documents"
)


def get_current_user():
    try:
        user_id = int(get_jwt_identity())
    except (TypeError, ValueError):
        return None

    return db.session.get(User, user_id)


@documents_bp.route("/<int:file_id>/ask", methods=["POST"])
@jwt_required()
def ask_document(file_id):
    user = get_current_user()
    if not user or not user.is_active:
        return jsonify({
            "success": False,
            "message": "User not found or inactive"
        }), 401

    uploaded = UploadedFile.query.filter_by(
        id=file_id,
        user_id=user.id
    ).first()

    if not uploaded:
        return jsonify({
            "success": False,
            "message": "Document not found"
        }), 404

    data = request.get_json(silent=True) or {}
    question = data.get("question")
    requested_model = data.get("model", DEFAULT_MODEL)

    if not isinstance(question, str) or not question.strip():
        return jsonify({
            "success": False,
            "message": "A question is required"
        }), 400

    if not isinstance(requested_model, str):
        return jsonify({
            "success": False,
            "message": "Invalid model"
        }), 400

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

    chunks = []
    if uploaded.status != "ready":
        return jsonify({
            "success": False,
            "message": (
                "This document has not been processed for search yet. "
                "Process it first."
            )
        }), 409

    try:
        results = search_document_chunks(
            file_id=uploaded.id,
            user_id=user.id,
            question=question.strip(),
            top_k=5,
        )
    except Exception:
        return jsonify({
            "success": False,
            "message": (
                "Could not search the document. Check that Ollama and the "
                "embedding model are available."
            )
        }), 503

    if not results:
        return jsonify({
            "success": False,
            "message": "This document has no indexed text to answer from."
        }), 400

    chunks = [entry["chunk"] for entry in results]
    context = "\n\n".join(
        f"[Excerpt {c.chunk_index + 1}"
        + (f" | page {c.page_number}" if c.page_number else "")
        + f"]\n{c.content}"
        for c in chunks
    )

    messages = [
        {
            "role": "system",
            "content": (
                "You are ChatGenius AI. Answer the user's question based strictly on "
                "the provided document excerpts. If the answer is not in the excerpts, "
                "state that clearly.\n\n"
                f"Document: {uploaded.original_filename}\n\n{context}"
            ),
        },
        {
            "role": "user",
            "content": question.strip(),
        },
    ]

    try:
        result = generate_response(
            messages=messages,
            model=ai_model.model_key,
            temperature=0.3,
        )
    except Exception:
        return jsonify({
            "success": False,
            "message": "Failed to generate answer from Ollama."
        }), 503

    return jsonify({
        "success": True,
        "document": uploaded.to_dict(),
        "question": question.strip(),
        "answer": result["content"],
        "model": result["model"],
        "sources": [
            {
                "file_id": uploaded.id,
                "filename": uploaded.original_filename,
                "page_number": entry["chunk"].page_number,
                "chunk_index": entry["chunk"].chunk_index,
                "relevance": entry["relevance"],
            }
            for entry in results
        ],
    }), 200


@documents_bp.route("/<int:file_id>/attach", methods=["POST"])
@jwt_required()
def attach_document_to_conversation(file_id):
    user = get_current_user()
    if not user or not user.is_active:
        return jsonify({
            "success": False,
            "message": "User not found or inactive"
        }), 401

    uploaded = UploadedFile.query.filter_by(
        id=file_id,
        user_id=user.id
    ).first()
    if not uploaded:
        return jsonify({
            "success": False,
            "message": "Document not found"
        }), 404

    data = request.get_json(silent=True) or {}
    conversation_id = data.get("conversation_id")
    if not isinstance(conversation_id, int) or isinstance(conversation_id, bool):
        return jsonify({
            "success": False,
            "message": "A valid conversation_id is required"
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

    session_link = DocumentSession.query.filter_by(
        conversation_id=conversation.id,
        uploaded_file_id=uploaded.id
    ).first()

    if not session_link:
        session_link = DocumentSession(
            conversation_id=conversation.id,
            uploaded_file_id=uploaded.id
        )
        db.session.add(session_link)
        db.session.commit()

    return jsonify({
        "success": True,
        "session": session_link.to_dict()
    }), 200
