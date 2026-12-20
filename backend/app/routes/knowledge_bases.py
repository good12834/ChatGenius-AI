from flask import Blueprint, request, jsonify
from flask_jwt_extended import jwt_required, get_jwt_identity

from app.extensions import db
from app.models import User, KnowledgeBase, UploadedFile

knowledge_bp = Blueprint(
    "knowledge_bases",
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


@knowledge_bp.route("", methods=["GET"])
@jwt_required()
def list_knowledge_bases():
    user = get_current_user()
    if not user or not user.is_active:
        return _unauthorized()

    collections = (
        KnowledgeBase.query
        .filter_by(user_id=user.id)
        .order_by(KnowledgeBase.created_at.desc())
        .all()
    )

    return jsonify({
        "success": True,
        "knowledge_bases": [item.to_dict() for item in collections]
    }), 200


@knowledge_bp.route("", methods=["POST"])
@jwt_required()
def create_knowledge_base():
    user = get_current_user()
    if not user or not user.is_active:
        return _unauthorized()

    data = request.get_json(silent=True) or {}
    name = data.get("name")
    description = data.get("description")

    if not isinstance(name, str) or not name.strip():
        return jsonify({
            "success": False,
            "message": "A knowledge base name is required"
        }), 400

    name = name.strip()
    if len(name) > 150:
        return jsonify({
            "success": False,
            "message": "Name cannot exceed 150 characters"
        }), 400

    if description is not None and not isinstance(description, str):
        return jsonify({
            "success": False,
            "message": "Description must be text"
        }), 400

    description = (description or "").strip() or None
    if description and len(description) > 500:
        return jsonify({
            "success": False,
            "message": "Description cannot exceed 500 characters"
        }), 400

    collection = KnowledgeBase(
        user_id=user.id,
        name=name,
        description=description
    )
    db.session.add(collection)
    db.session.commit()

    return jsonify({
        "success": True,
        "knowledge_base": collection.to_dict()
    }), 201


@knowledge_bp.route("/<int:collection_id>", methods=["GET"])
@jwt_required()
def get_knowledge_base(collection_id):
    user = get_current_user()
    if not user or not user.is_active:
        return _unauthorized()

    collection = _owned_collection(collection_id, user.id)
    if not collection:
        return jsonify({
            "success": False,
            "message": "Knowledge base not found"
        }), 404

    documents = (
        collection.documents
        .order_by(UploadedFile.created_at.desc())
        .all()
    )

    return jsonify({
        "success": True,
        "knowledge_base": collection.to_dict(),
        "documents": [document.to_dict() for document in documents]
    }), 200


@knowledge_bp.route("/<int:collection_id>", methods=["PATCH"])
@jwt_required()
def update_knowledge_base(collection_id):
    user = get_current_user()
    if not user or not user.is_active:
        return _unauthorized()

    collection = _owned_collection(collection_id, user.id)
    if not collection:
        return jsonify({
            "success": False,
            "message": "Knowledge base not found"
        }), 404

    data = request.get_json(silent=True) or {}

    if "name" in data:
        name = data.get("name")
        if not isinstance(name, str) or not name.strip():
            return jsonify({
                "success": False,
                "message": "Name cannot be empty"
            }), 400
        name = name.strip()
        if len(name) > 150:
            return jsonify({
                "success": False,
                "message": "Name cannot exceed 150 characters"
            }), 400
        collection.name = name

    if "description" in data:
        description = data.get("description")
        if description is not None and not isinstance(description, str):
            return jsonify({
                "success": False,
                "message": "Description must be text"
            }), 400
        description = (description or "").strip() or None
        if description and len(description) > 500:
            return jsonify({
                "success": False,
                "message": "Description cannot exceed 500 characters"
            }), 400
        collection.description = description

    db.session.commit()

    return jsonify({
        "success": True,
        "knowledge_base": collection.to_dict()
    }), 200


@knowledge_bp.route("/<int:collection_id>", methods=["DELETE"])
@jwt_required()
def delete_knowledge_base(collection_id):
    user = get_current_user()
    if not user or not user.is_active:
        return _unauthorized()

    collection = _owned_collection(collection_id, user.id)
    if not collection:
        return jsonify({
            "success": False,
            "message": "Knowledge base not found"
        }), 404

    # Deleting a collection keeps its uploaded files and chunks; they simply
    # stop belonging to a collection.
    UploadedFile.query.filter_by(
        knowledge_base_id=collection.id
    ).update(
        {UploadedFile.knowledge_base_id: None},
        synchronize_session=False
    )

    db.session.delete(collection)
    db.session.commit()

    return jsonify({
        "success": True,
        "message": "Knowledge base deleted. Its documents were kept."
    }), 200


@knowledge_bp.route(
    "/<int:collection_id>/documents/<int:file_id>",
    methods=["POST"]
)
@jwt_required()
def add_document_to_knowledge_base(collection_id, file_id):
    user = get_current_user()
    if not user or not user.is_active:
        return _unauthorized()

    collection = _owned_collection(collection_id, user.id)
    if not collection:
        return jsonify({
            "success": False,
            "message": "Knowledge base not found"
        }), 404

    uploaded = UploadedFile.query.filter_by(
        id=file_id,
        user_id=user.id
    ).first()
    if not uploaded:
        return jsonify({
            "success": False,
            "message": "Document not found"
        }), 404

    uploaded.knowledge_base_id = collection.id
    db.session.commit()

    return jsonify({
        "success": True,
        "message": "Document added to the knowledge base",
        "document": uploaded.to_dict()
    }), 200


@knowledge_bp.route(
    "/<int:collection_id>/documents/<int:file_id>",
    methods=["DELETE"]
)
@jwt_required()
def remove_document_from_knowledge_base(collection_id, file_id):
    user = get_current_user()
    if not user or not user.is_active:
        return _unauthorized()

    collection = _owned_collection(collection_id, user.id)
    if not collection:
        return jsonify({
            "success": False,
            "message": "Knowledge base not found"
        }), 404

    uploaded = UploadedFile.query.filter_by(
        id=file_id,
        user_id=user.id,
        knowledge_base_id=collection.id
    ).first()
    if not uploaded:
        return jsonify({
            "success": False,
            "message": "Document not found in this knowledge base"
        }), 404

    uploaded.knowledge_base_id = None
    db.session.commit()

    return jsonify({
        "success": True,
        "message": "Document removed from the knowledge base"
    }), 200
