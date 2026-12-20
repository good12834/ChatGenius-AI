from flask import Blueprint, jsonify
from flask_jwt_extended import jwt_required, get_jwt_identity
from sqlalchemy import func

from app.extensions import db
from app.models import (
    User,
    KnowledgeBase,
    KnowledgeChatSession,
    KnowledgeChatMessage,
    UploadedFile,
    DocumentChunk,
)

analytics_bp = Blueprint(
    "knowledge_analytics",
    __name__,
    url_prefix="/api/knowledge-bases"
)


@analytics_bp.get("/<int:collection_id>/analytics")
@jwt_required()
def get_analytics(collection_id):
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

    collection = KnowledgeBase.query.filter_by(
        id=collection_id,
        user_id=user_id
    ).first()
    if not collection:
        return jsonify({
            "success": False,
            "message": "Knowledge base not found."
        }), 404

    document_count = UploadedFile.query.filter_by(
        knowledge_base_id=collection.id,
        user_id=user_id
    ).count()

    ready_documents = UploadedFile.query.filter_by(
        knowledge_base_id=collection.id,
        user_id=user_id,
        status="ready"
    ).count()

    chunk_count = (
        db.session.query(func.count(DocumentChunk.id))
        .join(
            UploadedFile,
            DocumentChunk.uploaded_file_id == UploadedFile.id
        )
        .filter(
            UploadedFile.knowledge_base_id == collection.id,
            UploadedFile.user_id == user_id,
            DocumentChunk.user_id == user_id,
        )
        .scalar()
    ) or 0

    session_ids = [
        row[0]
        for row in db.session.query(KnowledgeChatSession.id)
        .filter_by(
            knowledge_base_id=collection.id,
            user_id=user_id
        )
        .all()
    ]

    question_count = 0
    session_count = len(session_ids)
    if session_ids:
        question_count = (
            db.session.query(func.count(KnowledgeChatMessage.id))
            .filter(
                KnowledgeChatMessage.session_id.in_(session_ids),
                KnowledgeChatMessage.role == "user",
            )
            .scalar()
        ) or 0

    return jsonify({
        "success": True,
        "analytics": {
            "document_count": document_count,
            "ready_documents": ready_documents,
            "chunk_count": int(chunk_count),
            "question_count": int(question_count),
            "session_count": session_count,
            "status": "Ready" if ready_documents else "Empty",
        }
    }), 200
