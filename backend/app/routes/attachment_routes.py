import logging
import os

from flask import Blueprint, jsonify, request, send_file
from flask_jwt_extended import get_jwt_identity, jwt_required

from app.extensions import db
from app.models import Conversation, DocumentSession, UploadedFile, User
from app.services.document_index_service import DocumentIndexService
from app.services.document_service import remove_stored_file, save_uploaded_file
from app.services.file_service import is_path_inside_upload_root

attachment_bp = Blueprint(
    "attachments",
    __name__,
    url_prefix="/api/attachments",
)

logger = logging.getLogger(__name__)


def _get_current_user():
    try:
        user_id = int(get_jwt_identity())
    except (TypeError, ValueError):
        return None
    return db.session.get(User, user_id)


def _unauthorized():
    return jsonify({
        "success": False,
        "message": "User not found or inactive.",
    }), 401


@attachment_bp.post("")
@jwt_required()
def upload_attachment():
    user = _get_current_user()
    if not user or not user.is_active:
        return _unauthorized()

    if "file" not in request.files:
        return jsonify({
            "success": False,
            "message": "No file part provided.",
        }), 400

    file_storage = request.files["file"]
    conversation_id_raw = request.form.get("conversation_id")
    conversation_id = None

    if conversation_id_raw:
        try:
            conversation_id = int(conversation_id_raw)
        except (TypeError, ValueError):
            return jsonify({
                "success": False,
                "message": "Invalid conversation ID.",
            }), 400

        conversation = Conversation.query.filter_by(
            id=conversation_id,
            user_id=user.id,
        ).first()
        if not conversation:
            return jsonify({
                "success": False,
                "message": "Conversation not found.",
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
            "message": str(err),
        }), 400
    except Exception:
        logger.exception("Unexpected error while saving an attachment")
        return jsonify({
            "success": False,
            "message": "The file could not be uploaded.",
        }), 500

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
        "message": "Attachment uploaded successfully.",
        "attachment": uploaded.to_dict(),
    }), 201


@attachment_bp.get("")
@jwt_required()
def list_attachments():
    user = _get_current_user()
    if not user or not user.is_active:
        return _unauthorized()

    conversation_id = request.args.get("conversation_id")
    if conversation_id:
        try:
            conv_id_int = int(conversation_id)
        except (TypeError, ValueError):
            return jsonify({
                "success": False,
                "message": "Invalid conversation ID.",
            }), 400

        conversation = Conversation.query.filter_by(
            id=conv_id_int,
            user_id=user.id,
        ).first()
        if not conversation:
            return jsonify({
                "success": False,
                "message": "Conversation not found.",
            }), 404

        file_ids = [
            link.uploaded_file_id
            for link in DocumentSession.query.filter_by(
                conversation_id=conv_id_int
            ).all()
        ]
        files = (
            UploadedFile.query
            .filter(
                UploadedFile.user_id == user.id,
                UploadedFile.id.in_(file_ids),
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
        "attachments": [f.to_dict() for f in files],
    }), 200


@attachment_bp.post("/<int:attachment_id>/process")
@jwt_required()
def process_attachment(attachment_id):
    user = _get_current_user()
    if not user or not user.is_active:
        return _unauthorized()

    uploaded = UploadedFile.query.filter_by(
        id=attachment_id,
        user_id=user.id,
    ).first()
    if not uploaded:
        return jsonify({
            "success": False,
            "message": "Attachment not found.",
        }), 404

    if uploaded.status == "processing":
        return jsonify({
            "success": False,
            "message": "This attachment is already being processed.",
        }), 409

    try:
        chunks_created = DocumentIndexService.index_file(uploaded)
    except ValueError as err:
        return jsonify({
            "success": False,
            "message": str(err),
        }), 400
    except Exception:
        logger.exception("Attachment indexing failed for %s", attachment_id)
        return jsonify({
            "success": False,
            "message": (
                "Attachment indexing failed. Check that Ollama and the "
                "embedding model are available."
            ),
        }), 503

    return jsonify({
        "success": True,
        "message": "Attachment processed successfully.",
        "chunks_created": chunks_created,
        "attachment": uploaded.to_dict(),
    }), 200


@attachment_bp.get("/<int:attachment_id>/download")
@jwt_required()
def download_attachment(attachment_id):
    user = _get_current_user()
    if not user or not user.is_active:
        return _unauthorized()

    uploaded = UploadedFile.query.filter_by(
        id=attachment_id,
        user_id=user.id,
    ).first()
    if not uploaded:
        return jsonify({
            "success": False,
            "message": "Attachment not found.",
        }), 404

    if (
        not is_path_inside_upload_root(uploaded.storage_path)
        or not os.path.isfile(uploaded.storage_path)
    ):
        return jsonify({
            "success": False,
            "message": "Attachment is no longer available.",
        }), 404

    return send_file(
        uploaded.storage_path,
        mimetype=uploaded.mime_type or "application/octet-stream",
        as_attachment=True,
        download_name=uploaded.original_filename,
    )


@attachment_bp.delete("/<int:attachment_id>")
@jwt_required()
def delete_attachment(attachment_id):
    user = _get_current_user()
    if not user or not user.is_active:
        return _unauthorized()

    uploaded = UploadedFile.query.filter_by(
        id=attachment_id,
        user_id=user.id,
    ).first()
    if not uploaded:
        return jsonify({
            "success": False,
            "message": "Attachment not found.",
        }), 404

    storage_path = uploaded.storage_path
    if not is_path_inside_upload_root(storage_path):
        storage_path = None

    try:
        db.session.delete(uploaded)
        db.session.commit()
    except Exception:
        db.session.rollback()
        logger.exception("Could not delete attachment %s", attachment_id)
        return jsonify({
            "success": False,
            "message": "The attachment could not be deleted.",
        }), 500

    remove_stored_file(storage_path)

    return jsonify({
        "success": True,
        "message": "Attachment deleted successfully.",
    }), 200
