import logging
import os

from flask import Blueprint, jsonify, request, send_file
from flask_jwt_extended import get_jwt_identity, jwt_required

from app.extensions import db
from app.models import DocumentChunk, UploadedFile, User
from app.services.file_intelligence_service import (
    FileIntelligenceService,
    FileNotOwnedError,
    FileNotReadyError,
)
from app.services.document_comparison_service import compare_documents
from app.services.file_service import IMAGE_EXTENSIONS, is_path_inside_upload_root

file_intelligence_bp = Blueprint(
    "file_intelligence",
    __name__,
    url_prefix="/api/files",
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


@file_intelligence_bp.post("/ask")
@jwt_required()
def ask_files():
    user = _get_current_user()
    if not user or not user.is_active:
        return _unauthorized()

    data = request.get_json(silent=True) or {}
    attachment_ids = data.get("attachment_ids")
    conversation_id = data.get("conversation_id")
    question = (data.get("question") or "").strip()
    provider = (data.get("provider") or "local").strip().lower()

    if (
        not isinstance(attachment_ids, list)
        or not attachment_ids
        or any(
            not isinstance(item, int) or isinstance(item, bool)
            for item in attachment_ids
        )
    ):
        return jsonify({
            "success": False,
            "message": "attachment_ids must be a non-empty list of integers.",
        }), 400

    if len(attachment_ids) > 20:
        return jsonify({
            "success": False,
            "message": "You can query at most 20 files at once.",
        }), 400

    if conversation_id is not None and (
        not isinstance(conversation_id, int)
        or isinstance(conversation_id, bool)
    ):
        return jsonify({
            "success": False,
            "message": "Invalid conversation_id.",
        }), 400

    if not question:
        return jsonify({
            "success": False,
            "message": "A question is required.",
        }), 400

    if len(question) > 5000:
        return jsonify({
            "success": False,
            "message": "The question is too long.",
        }), 400

    if provider not in ("local", "cloud", "auto"):
        return jsonify({
            "success": False,
            "message": "provider must be 'local', 'cloud', or 'auto'.",
        }), 400

    try:
        result = FileIntelligenceService.ask(
            user_id=user.id,
            attachment_ids=attachment_ids,
            question=question,
            conversation_id=conversation_id,
            provider=provider,
        )
    except FileNotOwnedError as exc:
        return jsonify({
            "success": False,
            "message": str(exc),
        }), 404
    except FileNotReadyError as exc:
        return jsonify({
            "success": False,
            "message": str(exc),
        }), 409
    except ValueError as exc:
        return jsonify({
            "success": False,
            "message": str(exc),
        }), 400
    except Exception as exc:
        logger.exception("File intelligence request failed")
        return jsonify({
            "success": False,
            "message": str(exc) or "Unable to analyze the selected files.",
        }), 503

    return jsonify({
        "success": True,
        "answer": result["answer"],
        "provider": result["provider"],
        "sources": result["sources"],
    }), 200


@file_intelligence_bp.get("/<int:file_id>/preview")
@jwt_required()
def preview_file(file_id):
    user = _get_current_user()
    if not user or not user.is_active:
        return _unauthorized()

    uploaded = UploadedFile.query.filter_by(
        id=file_id,
        user_id=user.id,
    ).first()
    if not uploaded:
        return jsonify({
            "success": False,
            "message": "File not found.",
        }), 404

    if (uploaded.file_extension or "").lower() in IMAGE_EXTENSIONS:
        if (
            not is_path_inside_upload_root(uploaded.storage_path)
            or not os.path.isfile(uploaded.storage_path)
        ):
            return jsonify({
                "success": False,
                "message": "File is no longer available.",
            }), 404
        return send_file(
            uploaded.storage_path,
            mimetype=uploaded.mime_type or "image/png",
            as_attachment=False,
        )

    return jsonify({
        "success": True,
        "file": uploaded.to_dict(),
    }), 200


@file_intelligence_bp.post("/compare")
@jwt_required()
def compare_files():
    """Compare 2-5 indexed documents and return a validated comparison report."""
    user = _get_current_user()
    if not user or not user.is_active:
        return _unauthorized()

    data = request.get_json(silent=True) or {}
    file_ids = data.get("file_ids")
    model = data.get("model")

    if (
        not isinstance(file_ids, list)
        or len(file_ids) < 2
        or any(
            not isinstance(item, int) or isinstance(item, bool)
            for item in file_ids
        )
    ):
        return jsonify({
            "success": False,
            "message": "file_ids must be a list with at least two integer IDs.",
        }), 400

    if len(file_ids) > 5:
        return jsonify({
            "success": False,
            "message": "You can compare up to five files at once.",
        }), 400

    files = (
        UploadedFile.query
        .filter(UploadedFile.id.in_(file_ids), UploadedFile.user_id == user.id)
        .all()
    )
    if len(files) != len(file_ids):
        return jsonify({
            "success": False,
            "message": "One or more files were not found or are not owned by you.",
        }), 404

    # Build document payloads from indexed chunk content.
    documents = []
    for uploaded in files:
        chunks = (
            DocumentChunk.query
            .filter_by(uploaded_file_id=uploaded.id, user_id=user.id)
            .order_by(DocumentChunk.chunk_index.asc())
            .all()
        )
        if not chunks:
            return jsonify({
                "success": False,
                "message": (
                    f"File '{uploaded.original_filename}' has no indexed "
                    "content. Process it first."
                ),
            }), 409

        content = "\n".join(chunk.content for chunk in chunks)
        documents.append({
            "id": uploaded.id,
            "name": uploaded.original_filename,
            "content": content,
        })

    try:
        result = compare_documents(documents, model=model)
    except ValueError as error:
        return jsonify({
            "success": False,
            "message": str(error),
        }), 400
    except Exception:
        logger.exception("Document comparison failed")
        return jsonify({
            "success": False,
            "message": (
                "Document comparison failed. Check that Ollama is available."
            ),
        }), 503

    return jsonify({
        "success": True,
        "comparison": result,
    }), 200
