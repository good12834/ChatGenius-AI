from flask import Blueprint, jsonify, request
from flask_jwt_extended import jwt_required, get_jwt_identity

from app.extensions import db
from app.models import User, KnowledgeBase, KnowledgeChatSession

sessions_bp = Blueprint(
    "knowledge_sessions",
    __name__,
    url_prefix="/api/knowledge-bases"
)


def get_current_user():
    try:
        user_id = int(get_jwt_identity())
    except (TypeError, ValueError):
        return None

    return db.session.get(User, user_id)


def _unauthorized():
    return jsonify({
        "success": False,
        "message": "User not found or inactive"
    }), 401


def _owned_collection(collection_id, user_id):
    return KnowledgeBase.query.filter_by(
        id=collection_id,
        user_id=user_id
    ).first()


def _owned_session(collection_id, session_id, user_id):
    return KnowledgeChatSession.query.filter_by(
        id=session_id,
        knowledge_base_id=collection_id,
        user_id=user_id
    ).first()


@sessions_bp.route("/<int:collection_id>/sessions", methods=["POST"])
@jwt_required()
def create_session(collection_id):
    user = get_current_user()
    if not user or not user.is_active:
        return _unauthorized()

    collection = _owned_collection(collection_id, user.id)
    if not collection:
        return jsonify({
            "success": False,
            "message": "Knowledge base not found."
        }), 404

    data = request.get_json(silent=True) or {}
    title = data.get("title", "New chat")

    if not isinstance(title, str):
        return jsonify({
            "success": False,
            "message": "Title must be text."
        }), 400

    title = title.strip() or "New chat"
    if len(title) > 200:
        return jsonify({
            "success": False,
            "message": "Title cannot exceed 200 characters."
        }), 400

    session = KnowledgeChatSession(
        user_id=user.id,
        knowledge_base_id=collection.id,
        title=title
    )
    db.session.add(session)
    db.session.commit()

    return jsonify({
        "success": True,
        "session": session.to_dict()
    }), 201


@sessions_bp.route("/<int:collection_id>/sessions", methods=["GET"])
@jwt_required()
def list_sessions(collection_id):
    user = get_current_user()
    if not user or not user.is_active:
        return _unauthorized()

    collection = _owned_collection(collection_id, user.id)
    if not collection:
        return jsonify({
            "success": False,
            "message": "Knowledge base not found."
        }), 404

    sessions = (
        KnowledgeChatSession.query
        .filter_by(
            knowledge_base_id=collection.id,
            user_id=user.id
        )
        .order_by(KnowledgeChatSession.updated_at.desc())
        .all()
    )

    return jsonify({
        "success": True,
        "sessions": [session.to_dict() for session in sessions]
    }), 200


@sessions_bp.route(
    "/<int:collection_id>/sessions/<int:session_id>",
    methods=["GET"]
)
@jwt_required()
def get_session(collection_id, session_id):
    user = get_current_user()
    if not user or not user.is_active:
        return _unauthorized()

    session = _owned_session(collection_id, session_id, user.id)
    if not session:
        return jsonify({
            "success": False,
            "message": "Chat session not found."
        }), 404

    return jsonify({
        "success": True,
        "session": session.to_dict(),
        "messages": [message.to_dict() for message in session.messages]
    }), 200


@sessions_bp.route(
    "/<int:collection_id>/sessions/<int:session_id>",
    methods=["DELETE"]
)
@jwt_required()
def delete_session(collection_id, session_id):
    user = get_current_user()
    if not user or not user.is_active:
        return _unauthorized()

    session = _owned_session(collection_id, session_id, user.id)
    if not session:
        return jsonify({
            "success": False,
            "message": "Chat session not found."
        }), 404

    db.session.delete(session)
    db.session.commit()

    return jsonify({
        "success": True,
        "message": "Chat session deleted."
    }), 200
