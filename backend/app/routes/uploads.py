from flask import Blueprint, request, jsonify
from flask_jwt_extended import jwt_required, get_jwt_identity

from extensions import db
from app.models import User, Conversation, UploadedFile, DocumentSession
from app.services.document_service import save_uploaded_file, remove_stored_file

uploads_bp = Blueprint(
    "uploads",
    __name__,
    url_prefix="/api/uploads"
)


def get_current_user():
    try:
        user_id = int(get_jwt_identity())
    except (TypeError, ValueError):
        return None

    return db.session.get(User, user_id)


@uploads_bp.route("", methods=["POST"])
@jwt_required()
def upload_file():
    user = get_current_user()
    if not user or not user.is_active:
        return jsonify({
            "success": False,
            "message": "User not found or inactive"
        }), 401

    if "file" not in request.files:
        return jsonify({
            "success": False,
            "message": "No file part provided"
        }), 400

    file_storage = request.files["file"]
    conversation_id_raw = request.form.get("conversation_id")
    conversation_id = None

    if conversation_id_raw:
        try:
            conversation_id = int(conversation_id_raw)
        except ValueError:
            return jsonify({
                "success": False,
                "message": "Invalid conversation_id"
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

    try:
        uploaded = save_uploaded_file(
            file_storage,
            user_id=user.id,
            conversation_id=conversation_id,
        )
    except ValueError as err:
        return jsonify({
            "success": False,
            "message": str(err)
        }), 400

    if conversation_id:
        existing_link = DocumentSession.query.filter_by(
            conversation_id=conversation_id,
            uploaded_file_id=uploaded.id,
        ).first()
        if not existing_link:
            db.session.add(
                DocumentSession(
                    conversation_id=conversation_id,
                    uploaded_file_id=uploaded.id,
                )
            )
            db.session.commit()

    return jsonify({
        "success": True,
        "file": uploaded.to_dict()
    }), 201


@uploads_bp.route("", methods=["GET"])
@jwt_required()
def list_uploads():
    user = get_current_user()
    if not user or not user.is_active:
        return jsonify({
            "success": False,
            "message": "User not found or inactive"
        }), 401

    conversation_id = request.args.get("conversation_id")

    if conversation_id:
        try:
            conv_id_int = int(conversation_id)
        except ValueError:
            return jsonify({
                "success": False,
                "message": "Invalid conversation_id"
            }), 400

        sessions = DocumentSession.query.filter_by(conversation_id=conv_id_int).all()
        file_ids = [s.uploaded_file_id for s in sessions]
        files = (
            UploadedFile.query
            .filter(
                UploadedFile.user_id == user.id,
                UploadedFile.id.in_(file_ids) if file_ids else False,
            )
            .order_by(UploadedFile.created_at.desc())
            .all()
            if file_ids
            else []
        )
    else:
        files = (
            UploadedFile.query
            .filter_by(user_id=user.id)
            .order_by(UploadedFile.created_at.desc())
            .all()
        )

    return jsonify({
        "success": True,
        "files": [f.to_dict() for f in files]
    }), 200


@uploads_bp.route("/<int:file_id>", methods=["DELETE"])
@jwt_required()
def delete_upload(file_id):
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
            "message": "File not found"
        }), 404

    storage_path = uploaded.storage_path
    db.session.delete(uploaded)
    db.session.commit()
    remove_stored_file(storage_path)

    return jsonify({
        "success": True,
        "message": "File deleted successfully"
    }), 200
