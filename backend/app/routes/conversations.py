from datetime import datetime, timezone

from flask import Blueprint, request, jsonify
from flask_jwt_extended import jwt_required, get_jwt_identity

from extensions import db
from app.models import User, Conversation, Message, DocumentSession

conversations_bp = Blueprint(
    "conversations",
    __name__,
    url_prefix="/api/conversations"
)


@conversations_bp.before_app_request
def normalize_path():
    # Strip trailing whitespace from request.path
    # This runs BEFORE route matching, so routes will match correctly
    # Flask decodes %20 to space BEFORE route matching, so we need to normalize
    if request.path != "/api" and request.path.rstrip().endswith(" "):
        # Normalize by stripping trailing whitespace
        request.path = request.path.rstrip(" /")
        if request.full_path:
            request.full_path = request.full_path.rstrip(" /")


def get_current_user():
    try:
        user_id = int(get_jwt_identity())
    except (TypeError, ValueError):
        return None

    return db.session.get(User, user_id)


@conversations_bp.route("", methods=["GET"])
@jwt_required()
def list_conversations():
    user = get_current_user()

    if not user or not user.is_active:
        return jsonify({
            "success": False,
            "message": "User not found or inactive"
        }), 401

    search = request.args.get("search", "").strip()

    query = Conversation.query.filter_by(
        user_id=user.id,
        is_archived=False
    )

    if search:
        query = query.filter(
            Conversation.title.ilike(f"%{search}%")
        )

    conversations = query.order_by(
        Conversation.updated_at.desc()
    ).all()

    return jsonify({
        "success": True,
        "conversations": [
            conversation.to_dict()
            for conversation in conversations
        ]
    }), 200


@conversations_bp.route("/archived", methods=["GET"])
@jwt_required()
def list_archived_conversations():
    user = get_current_user()

    if not user or not user.is_active:
        return jsonify({
            "success": False,
            "message": "User not found or inactive"
        }), 401

    conversations = (
        Conversation.query
        .filter_by(user_id=user.id, is_archived=True)
        .order_by(Conversation.updated_at.desc())
        .all()
    )

    return jsonify({
        "success": True,
        "conversations": [
            conversation.to_dict()
            for conversation in conversations
        ]
    }), 200


@conversations_bp.route("", methods=["POST"])
@jwt_required()
def create_conversation():
    user = get_current_user()

    if not user or not user.is_active:
        return jsonify({
            "success": False,
            "message": "User not found or inactive"
        }), 401

    data = request.get_json(silent=True) or {}
    title = data.get("title", "New Chat")

    if not isinstance(title, str):
        return jsonify({
            "success": False,
            "message": "Title must be text"
        }), 400

    title = title.strip() or "New Chat"

    if len(title) > 200:
        return jsonify({
            "success": False,
            "message": "Title cannot exceed 200 characters"
        }), 400

    conversation = Conversation(
        user_id=user.id,
        title=title
    )

    db.session.add(conversation)
    db.session.commit()

    return jsonify({
        "success": True,
        "conversation": conversation.to_dict()
    }), 201


@conversations_bp.route("/<int:conversation_id>", methods=["GET"])
@jwt_required()
def get_conversation(conversation_id):
    user = get_current_user()

    if not user or not user.is_active:
        return jsonify({
            "success": False,
            "message": "User not found or inactive"
        }), 401

    conversation = Conversation.query.filter_by(
        id=conversation_id,
        user_id=user.id
    ).first()

    if not conversation:
        return jsonify({
            "success": False,
            "message": "Conversation not found"
        }), 404

    conv_data = conversation.to_dict(include_messages=True)
    sessions = DocumentSession.query.filter_by(conversation_id=conversation.id).all()
    conv_data["files"] = [
        session.uploaded_file.to_dict()
        for session in sessions
        if session.uploaded_file
    ]

    return jsonify({
        "success": True,
        "conversation": conv_data
    }), 200


@conversations_bp.route("/<int:conversation_id>", methods=["PATCH"])
@jwt_required()
def update_conversation(conversation_id):
    user = get_current_user()

    if not user or not user.is_active:
        return jsonify({
            "success": False,
            "message": "User not found or inactive"
        }), 401

    conversation = Conversation.query.filter_by(
        id=conversation_id,
        user_id=user.id
    ).first()

    if not conversation:
        return jsonify({
            "success": False,
            "message": "Conversation not found"
        }), 404

    data = request.get_json(silent=True) or {}

    if "title" in data:
        if not isinstance(data["title"], str):
            return jsonify({
                "success": False,
                "message": "Title must be text"
            }), 400

        title = data["title"].strip()
        if not title or len(title) > 200:
            return jsonify({
                "success": False,
                "message": "Title must contain 1–200 characters"
            }), 400

        conversation.title = title

    if "is_archived" in data:
        if not isinstance(data["is_archived"], bool):
            return jsonify({
                "success": False,
                "message": "is_archived must be true or false"
            }), 400

        conversation.is_archived = data["is_archived"]

    conversation.updated_at = datetime.now(timezone.utc)

    db.session.commit()

    return jsonify({
        "success": True,
        "conversation": conversation.to_dict()
    }), 200


@conversations_bp.route("/<int:conversation_id>", methods=["DELETE"])
@jwt_required()
def delete_conversation(conversation_id):
    user = get_current_user()

    if not user or not user.is_active:
        return jsonify({
            "success": False,
            "message": "User not found or inactive"
        }), 401

    conversation = Conversation.query.filter_by(
        id=conversation_id,
        user_id=user.id
    ).first()

    if not conversation:
        return jsonify({
            "success": False,
            "message": "Conversation not found"
        }), 404

    db.session.delete(conversation)
    db.session.commit()

    return jsonify({
        "success": True,
        "message": "Conversation deleted successfully"
    }), 200


@conversations_bp.route("/<int:conversation_id>/messages", methods=["POST"])
@jwt_required()
def create_message(conversation_id):
    user = get_current_user()

    if not user or not user.is_active:
        return jsonify({
            "success": False,
            "message": "User not found or inactive"
        }), 401

    conversation = Conversation.query.filter_by(
        id=conversation_id,
        user_id=user.id
    ).first()

    if not conversation:
        return jsonify({
            "success": False,
            "message": "Conversation not found"
        }), 404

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

    message = Message(
        conversation_id=conversation.id,
        role="user",
        content=content.strip()
    )

    # Give a new conversation its first message as its title.
    if conversation.title == "New Chat":
        conversation.title = content.strip()[:60]

    conversation.updated_at = datetime.now(timezone.utc)

    db.session.add(message)
    db.session.commit()

    return jsonify({
        "success": True,
        "message": message.to_dict()
    }), 201
