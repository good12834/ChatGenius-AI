from flask import Blueprint, jsonify
from flask_jwt_extended import jwt_required
from sqlalchemy import text
from app.extensions import db
from app.services.provider_resilience import get_reliability_snapshot

health_bp = Blueprint("health", __name__)


@health_bp.route("/", methods=["GET"], strict_slashes=False)
def api_root():
    """Root API endpoint — returns basic backend information."""
    return jsonify({
        "success": True,
        "message": "ChatGenius AI API",
        "status": "running",
        "version": "1.0.0",
        "endpoints": {
            "health": "/api/health",
            "auth": "/api/auth",
            "conversations": "/api/conversations",
        },
    }), 200


@health_bp.route("/health", methods=["GET"])
def health_check():
    try:
        db.session.execute(text("SELECT 1"))

        return jsonify({
            "success": True,
            "message": "ChatGenius AI backend is running",
            "database": "connected",
            "status": "healthy"
        }), 200

    except Exception:
        db.session.rollback()

        return jsonify({
            "success": False,
            "message": "Backend is running but database connection failed",
            "database": "disconnected",
            "status": "degraded"
        }), 503


@health_bp.route("/health/providers", methods=["GET"])
@jwt_required()
def provider_health():
    """Sanitized provider reliability snapshot for the settings dashboard."""
    snapshot = get_reliability_snapshot()
    return jsonify({"success": True, **snapshot}), 200
