import logging
import os
import uuid

from flask import Blueprint, jsonify, request, current_app, send_file
from flask_jwt_extended import jwt_required, get_jwt_identity

from app.extensions import db
from app.models import (
    User,
    UploadedFile,
    DocumentChunk,
    DocumentAnalysis,
    GeneratedReport,
)
from app.services.document_classification_service import classify_document
from app.services.document_summary_service import summarize_document
from app.services.information_extraction_service import extract_information
from app.services.document_comparison_service import compare_documents
from app.services.pdf_report_service import build_pdf_report

intelligence_bp = Blueprint(
    "document_intelligence",
    __name__,
    url_prefix="/api/intelligence"
)

logger = logging.getLogger(__name__)


def get_current_user():
    try:
        user_id = int(get_jwt_identity())
    except (TypeError, ValueError):
        return None

    return db.session.get(User, user_id)


def _document_text(document):
    """Return the extracted text for a document, or an empty string."""
    chunks = (
        DocumentChunk.query
        .filter_by(uploaded_file_id=document.id)
        .order_by(DocumentChunk.chunk_index.asc())
        .all()
    )

    return "\n\n".join(
        chunk.content for chunk in chunks if chunk.content
    )


def _requested_model(data):
    """Validate the optional model field.

    Returns ``(model_name, error_response)``.
    """
    requested_model = data.get("model")

    if requested_model is not None and (
        not isinstance(requested_model, str)
        or not requested_model.strip()
    ):
        return None, (jsonify({
            "success": False,
            "message": "Invalid model"
        }), 400)

    if requested_model:
        return requested_model.strip(), None

    return current_app.config.get("OLLAMA_DEFAULT_MODEL", "llama3.2"), None


@intelligence_bp.route(
    "/documents/<int:document_id>/classify",
    methods=["POST"]
)
@jwt_required()
def classify_uploaded_document(document_id):
    user = get_current_user()
    if not user or not user.is_active:
        return jsonify({
            "success": False,
            "message": "User not found or inactive"
        }), 401

    # Check document ownership.
    document = UploadedFile.query.filter_by(
        id=document_id,
        user_id=user.id
    ).first()

    if not document:
        return jsonify({
            "success": False,
            "message": "Document not found"
        }), 404

    chunks = (
        DocumentChunk.query
        .filter_by(uploaded_file_id=document.id)
        .order_by(DocumentChunk.chunk_index.asc())
        .all()
    )

    if not chunks:
        return jsonify({
            "success": False,
            "message": "Document must be processed before it can be classified."
        }), 400

    document_text = "\n\n".join(
        chunk.content for chunk in chunks if chunk.content
    )

    if not document_text.strip():
        return jsonify({
            "success": False,
            "message": "No extracted document text is available."
        }), 400

    data = request.get_json(silent=True) or {}
    requested_model = data.get("model")

    if requested_model is not None and (
        not isinstance(requested_model, str)
        or not requested_model.strip()
    ):
        return jsonify({
            "success": False,
            "message": "Invalid model"
        }), 400

    model_name = (
        requested_model.strip()
        if requested_model
        else current_app.config.get("OLLAMA_DEFAULT_MODEL", "llama3.2")
    )

    try:
        classification = classify_document(
            document_text,
            model=model_name
        )
    except ValueError as error:
        return jsonify({
            "success": False,
            "message": str(error)
        }), 400
    except Exception:
        logger.exception("Document classification failed")
        return jsonify({
            "success": False,
            "message": (
                "Document classification failed. Check that Ollama is "
                "running and the selected model is installed."
            )
        }), 503

    analysis = DocumentAnalysis(
        user_id=user.id,
        uploaded_file_id=document.id,
        analysis_type="classification",
        result=classification,
        model_name=model_name,
        status="completed",
    )

    db.session.add(analysis)
    db.session.commit()

    return jsonify({
        "success": True,
        "message": "Document classified successfully.",
        "analysis": analysis.to_dict()
    }), 201


@intelligence_bp.route(
    "/documents/<int:document_id>/summarize",
    methods=["POST"]
)
@jwt_required()
def summarize_uploaded_document(document_id):
    user = get_current_user()
    if not user or not user.is_active:
        return jsonify({
            "success": False,
            "message": "User not found or inactive"
        }), 401

    document = UploadedFile.query.filter_by(
        id=document_id,
        user_id=user.id
    ).first()

    if not document:
        return jsonify({
            "success": False,
            "message": "Document not found."
        }), 404

    # "processed" is the legacy status used by older uploads.
    if document.status not in ("ready", "processed"):
        return jsonify({
            "success": False,
            "message": "Process the document before summarizing."
        }), 400

    document_text = _document_text(document)
    if not document_text.strip():
        return jsonify({
            "success": False,
            "message": "No extracted document text is available."
        }), 400

    data = request.get_json(silent=True) or {}
    summary_type = data.get("summary_type", "detailed")

    if summary_type not in ("short", "detailed"):
        return jsonify({
            "success": False,
            "message": "Summary type must be short or detailed."
        }), 400

    model_name, model_error = _requested_model(data)
    if model_error:
        return model_error

    try:
        summary = summarize_document(
            document_text,
            summary_type=summary_type,
            model=model_name
        )
    except ValueError as error:
        return jsonify({
            "success": False,
            "message": str(error)
        }), 400
    except Exception:
        logger.exception("Document summarization failed")
        return jsonify({
            "success": False,
            "message": (
                "Document summarization failed. Check that Ollama is "
                "running and the selected model is installed."
            )
        }), 503

    analysis = DocumentAnalysis(
        user_id=user.id,
        uploaded_file_id=document.id,
        analysis_type="summary",
        result=summary,
        model_name=model_name,
        status="completed",
    )

    db.session.add(analysis)
    db.session.commit()

    return jsonify({
        "success": True,
        "message": "Document summarized successfully.",
        "analysis": analysis.to_dict()
    }), 201


@intelligence_bp.route(
    "/documents/<int:document_id>/extract",
    methods=["POST"]
)
@jwt_required()
def extract_document_information(document_id):
    user = get_current_user()
    if not user or not user.is_active:
        return jsonify({
            "success": False,
            "message": "User not found or inactive"
        }), 401

    document = UploadedFile.query.filter_by(
        id=document_id,
        user_id=user.id
    ).first()

    if not document:
        return jsonify({
            "success": False,
            "message": "Document not found."
        }), 404

    # "processed" is the legacy status used by older uploads.
    if document.status not in ("ready", "processed"):
        return jsonify({
            "success": False,
            "message": "Process the document before extraction."
        }), 400

    document_text = _document_text(document)
    if not document_text.strip():
        return jsonify({
            "success": False,
            "message": "No extracted document text is available."
        }), 400

    data = request.get_json(silent=True) or {}

    model_name, model_error = _requested_model(data)
    if model_error:
        return model_error

    try:
        extraction = extract_information(
            document_text,
            model=model_name
        )
    except ValueError as error:
        return jsonify({
            "success": False,
            "message": str(error)
        }), 400
    except Exception:
        logger.exception("Document information extraction failed")
        return jsonify({
            "success": False,
            "message": (
                "Document information extraction failed. Check that Ollama "
                "is running and the selected model is installed."
            )
        }), 503

    analysis = DocumentAnalysis(
        user_id=user.id,
        uploaded_file_id=document.id,
        analysis_type="extraction",
        result=extraction,
        model_name=model_name,
        status="completed",
    )

    db.session.add(analysis)
    db.session.commit()

    return jsonify({
        "success": True,
        "message": "Information extracted successfully.",
        "analysis": analysis.to_dict()
    }), 201


@intelligence_bp.route(
    "/compare",
    methods=["POST"]
)
@jwt_required()
def compare_uploaded_documents():
    user = get_current_user()
    if not user or not user.is_active:
        return jsonify({
            "success": False,
            "message": "User not found or inactive"
        }), 401

    data = request.get_json(silent=True) or {}
    document_ids = data.get("document_ids")

    if not isinstance(document_ids, list):
        return jsonify({
            "success": False,
            "message": "document_ids must be a list."
        }), 400

    if (
        len(document_ids) < 2
        or len(document_ids) > 5
        or any(
            isinstance(item, bool) or not isinstance(item, int)
            for item in document_ids
        )
        or len(set(document_ids)) != len(document_ids)
    ):
        return jsonify({
            "success": False,
            "message": "Select 2-5 unique document IDs."
        }), 400

    documents_by_id = {
        document.id: document
        for document in UploadedFile.query.filter(
            UploadedFile.id.in_(document_ids),
            UploadedFile.user_id == user.id
        ).all()
    }

    if len(documents_by_id) != len(document_ids):
        return jsonify({
            "success": False,
            "message": "One or more documents not found."
        }), 404

    # Keep the user's selection order; it defines the primary document.
    documents = [
        documents_by_id[document_id] for document_id in document_ids
    ]

    # "processed" is the legacy status used by older uploads.
    if any(
        document.status not in ("ready", "processed")
        for document in documents
    ):
        return jsonify({
            "success": False,
            "message": "All documents must be processed before comparison."
        }), 400

    document_payloads = []
    for document in documents:
        document_text = _document_text(document)
        if not document_text.strip():
            return jsonify({
                "success": False,
                "message": (
                    "No readable text was found in the selected documents."
                )
            }), 400

        document_payloads.append({
            "id": document.id,
            "name": document.original_filename or f"Document {document.id}",
            "content": document_text,
        })

    model_name, model_error = _requested_model(data)
    if model_error:
        return model_error

    try:
        comparison = compare_documents(
            document_payloads,
            model=model_name
        )
    except ValueError as error:
        return jsonify({
            "success": False,
            "message": str(error)
        }), 400
    except Exception:
        logger.exception("Document comparison failed")
        return jsonify({
            "success": False,
            "message": (
                "Document comparison failed. Check that Ollama is running "
                "and the selected model is installed."
            )
        }), 503

    analysis = DocumentAnalysis(
        user_id=user.id,
        uploaded_file_id=documents[0].id,
        analysis_type="comparison",
        result=comparison,
        model_name=model_name,
        status="completed",
    )

    db.session.add(analysis)
    db.session.commit()

    return jsonify({
        "success": True,
        "message": "Documents compared successfully.",
        "analysis": analysis.to_dict()
    }), 201


@intelligence_bp.route(
    "/documents/<int:document_id>/analyses",
    methods=["GET"]
)
@jwt_required()
def get_document_analyses(document_id):
    user = get_current_user()
    if not user or not user.is_active:
        return jsonify({
            "success": False,
            "message": "User not found or inactive"
        }), 401

    document = UploadedFile.query.filter_by(
        id=document_id,
        user_id=user.id
    ).first()

    if not document:
        return jsonify({
            "success": False,
            "message": "Document not found."
        }), 404

    analyses = (
        DocumentAnalysis.query
        .filter_by(
            uploaded_file_id=document.id,
            user_id=user.id
        )
        .order_by(DocumentAnalysis.created_at.desc())
        .all()
    )

    return jsonify({
        "success": True,
        "analyses": [
            analysis.to_dict() for analysis in analyses
        ]
    }), 200


@intelligence_bp.route(
    "/analyses",
    methods=["GET"]
)
@jwt_required()
def get_all_document_analyses():
    user = get_current_user()
    if not user or not user.is_active:
        return jsonify({
            "success": False,
            "message": "User not found or inactive"
        }), 401

    analyses = (
        DocumentAnalysis.query
        .filter_by(user_id=user.id, status="completed")
        .order_by(DocumentAnalysis.created_at.desc())
        .limit(100)
        .all()
    )

    document_ids = {analysis.uploaded_file_id for analysis in analyses}
    documents = {
        document.id: document.original_filename
        for document in UploadedFile.query.filter(
            UploadedFile.id.in_(document_ids),
            UploadedFile.user_id == user.id
        ).all()
    } if document_ids else {}

    return jsonify({
        "success": True,
        "analyses": [
            {
                **analysis.to_dict(),
                "document_name": documents.get(analysis.uploaded_file_id),
            }
            for analysis in analyses
        ]
    }), 200


def _reports_root():
    return os.path.realpath(current_app.config["REPORT_FOLDER"])


def _is_inside_reports_root(file_path):
    root = _reports_root()
    resolved = os.path.realpath(file_path)
    return os.path.commonpath([root, resolved]) == root


@intelligence_bp.route(
    "/reports",
    methods=["POST"]
)
@jwt_required()
def create_pdf_report():
    user = get_current_user()
    if not user or not user.is_active:
        return jsonify({
            "success": False,
            "message": "User not found or inactive"
        }), 401

    data = request.get_json(silent=True) or {}

    title = data.get("title", "Document Intelligence Report")
    if not isinstance(title, str):
        return jsonify({
            "success": False,
            "message": "Title must contain 1-255 characters."
        }), 400

    title = title.strip()
    if not title or len(title) > 255:
        return jsonify({
            "success": False,
            "message": "Title must contain 1-255 characters."
        }), 400

    analysis_ids = data.get("analysis_ids", [])
    if (
        not isinstance(analysis_ids, list)
        or not analysis_ids
        or len(analysis_ids) > 50
        or any(type(item) is not int or item <= 0 for item in analysis_ids)
        or len(set(analysis_ids)) != len(analysis_ids)
    ):
        return jsonify({
            "success": False,
            "message": "Select between 1 and 50 unique valid analysis IDs."
        }), 400

    analyses = DocumentAnalysis.query.filter(
        DocumentAnalysis.id.in_(analysis_ids),
        DocumentAnalysis.user_id == user.id,
        DocumentAnalysis.status == "completed"
    ).all()

    if len(analyses) != len(analysis_ids):
        return jsonify({
            "success": False,
            "message": "One or more analyses were not found."
        }), 404

    analyses_by_id = {analysis.id: analysis for analysis in analyses}
    analyses = [
        analyses_by_id[analysis_id] for analysis_id in analysis_ids
    ]

    document_ids = []
    for analysis in analyses:
        if analysis.uploaded_file_id not in document_ids:
            document_ids.append(analysis.uploaded_file_id)

    documents = {
        document.id: document.original_filename
        for document in UploadedFile.query.filter(
            UploadedFile.id.in_(document_ids),
            UploadedFile.user_id == user.id
        ).all()
    }

    report_payloads = [
        {
            "id": analysis.id,
            "analysis_type": analysis.analysis_type,
            "model_name": analysis.model_name,
            "created_at": (
                analysis.created_at.strftime("%d %B %Y, %H:%M")
                if analysis.created_at
                else None
            ),
            "document_name": documents.get(analysis.uploaded_file_id),
            "result": analysis.result or {},
        }
        for analysis in analyses
    ]

    file_name = f"document-intelligence-report-{uuid.uuid4().hex}.pdf"
    file_path = os.path.join(
        current_app.config["REPORT_FOLDER"],
        str(user.id),
        file_name
    )

    try:
        build_pdf_report(title, report_payloads, file_path)
    except Exception:
        logger.exception("PDF report generation failed")
        if os.path.isfile(file_path):
            os.remove(file_path)
        return jsonify({
            "success": False,
            "message": "PDF report generation failed."
        }), 503

    report = GeneratedReport(
        user_id=user.id,
        title=title,
        report_type="document_intelligence",
        document_ids=document_ids,
        analysis_ids=analysis_ids,
        file_name=file_name,
        file_path=file_path,
        status="completed",
    )

    try:
        db.session.add(report)
        db.session.commit()
    except Exception:
        db.session.rollback()
        logger.exception("Could not save the generated report")
        if os.path.isfile(file_path):
            os.remove(file_path)
        return jsonify({
            "success": False,
            "message": "Could not save the generated report."
        }), 500

    return jsonify({
        "success": True,
        "message": "PDF report generated successfully.",
        "report": report.to_dict()
    }), 201


@intelligence_bp.route(
    "/reports",
    methods=["GET"]
)
@jwt_required()
def list_pdf_reports():
    user = get_current_user()
    if not user or not user.is_active:
        return jsonify({
            "success": False,
            "message": "User not found or inactive"
        }), 401

    reports = (
        GeneratedReport.query
        .filter_by(user_id=user.id)
        .order_by(GeneratedReport.created_at.desc())
        .limit(100)
        .all()
    )

    return jsonify({
        "success": True,
        "reports": [report.to_dict() for report in reports]
    }), 200


@intelligence_bp.route(
    "/reports/<int:report_id>/download",
    methods=["GET"]
)
@jwt_required()
def download_pdf_report(report_id):
    user = get_current_user()
    if not user or not user.is_active:
        return jsonify({
            "success": False,
            "message": "User not found or inactive"
        }), 401

    report = GeneratedReport.query.filter_by(
        id=report_id,
        user_id=user.id
    ).first()

    if (
        not report
        or report.status != "completed"
        or not report.file_path
        or not _is_inside_reports_root(report.file_path)
        or not os.path.isfile(report.file_path)
    ):
        return jsonify({
            "success": False,
            "message": "Report not found."
        }), 404

    return send_file(
        report.file_path,
        mimetype="application/pdf",
        as_attachment=True,
        download_name=report.file_name,
    )
