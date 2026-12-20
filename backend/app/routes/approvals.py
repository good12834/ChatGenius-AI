import logging

from flask import Blueprint, jsonify, request
from flask_jwt_extended import get_jwt_identity, jwt_required

from extensions import db
from app.models import User
from app.services.approval_service import (
    ApprovalError,
    ApprovalForbidden,
    ApprovalNotFound,
    ApprovalService,
)

approvals_bp = Blueprint(
    "approvals",
    __name__,
    url_prefix="/api/agent/approvals",
)

logger = logging.getLogger(__name__)


def _current_user():
    try:
        user_id = int(get_jwt_identity())
    except (TypeError, ValueError):
        return None
    return db.session.get(User, user_id)


@approvals_bp.route("", methods=["GET"])
@approvals_bp.route("/", methods=["GET"])
@jwt_required()
def list_pending_approvals():
    user = _current_user()
    if not user or not user.is_active:
        return jsonify({
            "success": False,
            "message": "User not found or inactive",
        }), 401

    pending = ApprovalService.pending(user.id)
    return jsonify({
        "success": True,
        "count": len(pending),
        "approvals": pending,
    }), 200


@approvals_bp.route("/<approval_id>", methods=["POST"])
@jwt_required()
def resolve_approval(approval_id):
    user = _current_user()
    if not user or not user.is_active:
        return jsonify({
            "success": False,
            "message": "User not found or inactive",
        }), 401

    data = request.get_json(silent=True) or {}
    decision = data.get("decision")
    reason = data.get("reason")

    try:
        resolved = ApprovalService.resolve(
            approval_id,
            user.id,
            decision,
            reason=reason if isinstance(reason, str) else None,
        )
    except ValueError as error:
        return jsonify({"success": False, "message": str(error)}), 400
    except ApprovalNotFound as error:
        return jsonify({"success": False, "message": str(error)}), 404
    except ApprovalForbidden as error:
        return jsonify({"success": False, "message": str(error)}), 403
    except ApprovalError as error:
        return jsonify({"success": False, "message": str(error)}), 409

    return jsonify({"success": True, "approval": resolved}), 200
