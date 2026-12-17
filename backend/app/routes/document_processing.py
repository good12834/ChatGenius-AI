import logging

from flask import Blueprint, jsonify
from flask_jwt_extended import jwt_required, get_jwt_identity

from app.extensions import db
from app.models import User, UploadedFile
from app.services.document_processing_service import (
    process_uploaded_document
)

document_processing_bp = Blueprint(
    "document_processing",
    __name__,
    url_prefix="/api/documents"
)

logger = logging.getLogger(__name__)


@document_processing_bp.post("/<int:file_id>/process")
@jwt_required()
def process_document(file_id):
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

    uploaded_file = UploadedFile.query.filter_by(
        id=file_id,
        user_id=user.id
    ).first()

    if not uploaded_file:
        return jsonify({
            "success": False,
            "message": "Document not found."
        }), 404

    if uploaded_file.status == "processing":
        return jsonify({
            "success": False,
            "message": "This document is already being processed."
        }), 409

    try:
        chunks_created = process_uploaded_document(uploaded_file)
    except ValueError as error:
        return jsonify({
            "success": False,
            "message": str(error)
        }), 400
    except Exception:
        logger.exception("Document processing failed for file %s", file_id)
        return jsonify({
            "success": False,
            "message": (
                "Document processing failed. Check that Ollama and the "
                "embedding model are available."
            )
        }), 503

    return jsonify({
        "success": True,
        "message": "Document processed successfully.",
        "chunks_created": chunks_created,
        "status": uploaded_file.status,
        "file": uploaded_file.to_dict(),
    }), 200
