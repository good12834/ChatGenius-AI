from flask import Blueprint, request, jsonify
from flask_jwt_extended import jwt_required, get_jwt_identity

from extensions import db
from app.models import User, UserMemory, Conversation

memory_bp = Blueprint(
    "memory",
    __name__,
    url_prefix="/api/memory"
)


def get_current_user():
    try:
        user_id = int(get_jwt_identity())
    except (TypeError, ValueError):
        return None

    return db.session.get(User, user_id)


@memory_bp.route("", methods=["GET"])
@jwt_required()
def list_memories():
    user = get_current_user()
    if not user or not user.is_active:
        return jsonify({
            "success": False,
            "message": "User not found or inactive"
        }), 401

    memories = (
        UserMemory.query
        .filter_by(user_id=user.id)
        .order_by(UserMemory.created_at.desc())
        .all()
    )

    return jsonify({
        "success": True,
        "memories": [memory.to_dict() for memory in memories]
    }), 200


@memory_bp.route("", methods=["POST"])
@jwt_required()
def create_memory():
    user = get_current_user()
    if not user or not user.is_active:
        return jsonify({
            "success": False,
            "message": "User not found or inactive"
        }), 401

    data = request.get_json(silent=True) or {}
    content = data.get("content")
    category = data.get("category", "general")
    source_conversation_id = data.get("source_conversation_id")

    if not isinstance(content, str) or not content.strip():
        return jsonify({
            "success": False,
            "message": "Memory content is required"
        }), 400

    if len(content.strip()) > 2000:
        return jsonify({
            "success": False,
            "message": "Memory content cannot exceed 2000 characters"
        }), 400

    if not isinstance(category, str) or not category.strip():
        category = "general"

    if source_conversation_id is not None:
        if not isinstance(source_conversation_id, int) or isinstance(source_conversation_id, bool):
            return jsonify({
                "success": False,
                "message": "Invalid source_conversation_id"
            }), 400
        conv = Conversation.query.filter_by(
            id=source_conversation_id,
            user_id=user.id
        ).first()
        if not conv:
            source_conversation_id = None

    memory = UserMemory(
        user_id=user.id,
        content=content.strip(),
        category=category.strip()[:50],
        source_conversation_id=source_conversation_id,
    )
    db.session.add(memory)
    db.session.commit()

    return jsonify({
        "success": True,
        "memory": memory.to_dict()
    }), 201


@memory_bp.route("/<int:memory_id>", methods=["DELETE"])
@jwt_required()
def delete_memory(memory_id):
    user = get_current_user()
    if not user or not user.is_active:
        return jsonify({
            "success": False,
            "message": "User not found or inactive"
        }), 401

    memory = UserMemory.query.filter_by(
        id=memory_id,
        user_id=user.id
    ).first()

    if not memory:
        return jsonify({
            "success": False,
            "message": "Memory not found"
        }), 404

    db.session.delete(memory)
    db.session.commit()

    return jsonify({
        "success": True,
        "message": "Memory deleted successfully"
    }), 200
