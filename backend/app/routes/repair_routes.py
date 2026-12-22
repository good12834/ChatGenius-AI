"""Repair iteration API (start, status, events, cancel, resume, results)."""

from __future__ import annotations

import logging
import threading

from flask import Blueprint, current_app, jsonify, request
from flask_jwt_extended import get_jwt_identity, jwt_required

from app.models import RepairIterationRecord, RepairSessionRecord, User
from app.services.repair_analytics_service import RepairAnalyticsService
from app.services.repair_session_service import RepairSessionService
from extensions import db, limiter

repair_bp = Blueprint("repair", __name__, url_prefix="/api/repair")

logger = logging.getLogger(__name__)


def _current_user():
    try:
        user_id = int(get_jwt_identity())
    except (TypeError, ValueError):
        return None
    return db.session.get(User, user_id)


def _auth_error():
    return jsonify({
        "success": False,
        "message": "User not found or inactive",
    }), 401


def _launch(session_id, user_id, *, start_iteration=1, initial_hint=""):
    """Start the repair worker. Replaced synchronously in tests."""
    app = current_app._get_current_object()
    thread = threading.Thread(
        target=RepairSessionService.run_worker,
        args=(app, session_id, user_id),
        kwargs={
            "start_iteration": start_iteration,
            "initial_hint": initial_hint,
        },
        daemon=True,
        name=f"repair-{session_id}",
    )
    thread.start()


def _owned_session(session_id, user):
    RepairSessionService.mark_interrupted()
    return RepairSessionService.get(session_id, user.id)


def _string_list(value, name):
    if value is None:
        return [], None
    if not isinstance(value, list) or any(
        not isinstance(item, str) for item in value
    ):
        return None, f"{name} must be a list of strings"
    return value, None


@repair_bp.route("/iterations", methods=["POST"])
@limiter.limit("5 per minute")
@jwt_required()
def start_repair():
    user = _current_user()
    if not user or not user.is_active:
        return _auth_error()

    data = request.get_json(silent=True) or {}

    error_text = data.get("error_text")
    if not isinstance(error_text, str) or not error_text.strip():
        return jsonify({
            "success": False,
            "message": "error_text is required",
        }), 400

    plan_id = data.get("plan_id")
    if plan_id is not None:
        if not isinstance(plan_id, int) or isinstance(plan_id, bool):
            return jsonify({
                "success": False,
                "message": "Invalid plan_id",
            }), 400

        from app.models import DebuggingPlanRecord

        plan = DebuggingPlanRecord.query.filter_by(
            id=plan_id, user_id=user.id
        ).first()
        if plan is None:
            return jsonify({
                "success": False,
                "message": "Debugging plan not found",
            }), 404

    approved_scope, scope_error = _string_list(
        data.get("approved_scope"), "approved_scope"
    )
    if scope_error:
        return jsonify({"success": False, "message": scope_error}), 400

    test_files, tests_error = _string_list(
        data.get("test_files"), "test_files"
    )
    if tests_error:
        return jsonify({"success": False, "message": tests_error}), 400

    max_iterations = data.get("max_iterations", 3)
    if not isinstance(max_iterations, int) or isinstance(
        max_iterations, bool
    ):
        return jsonify({
            "success": False,
            "message": "max_iterations must be an integer",
        }), 400

    record = RepairSessionService.create(
        user.id,
        error_text=error_text.strip(),
        plan_id=plan_id,
        approved_scope=approved_scope,
        test_files=test_files,
        max_iterations=max_iterations,
    )

    _launch(record.id, user.id)

    return jsonify({
        "success": True,
        "session": record.to_dict(include_result=False),
    }), 202


@repair_bp.route("/iterations", methods=["GET"])
@jwt_required()
def list_repairs():
    user = _current_user()
    if not user or not user.is_active:
        return _auth_error()

    RepairSessionService.mark_interrupted()

    try:
        limit = max(1, min(50, int(request.args.get("limit", 20))))
        offset = max(0, int(request.args.get("offset", 0)))
    except (TypeError, ValueError):
        return jsonify({
            "success": False,
            "message": "Invalid pagination",
        }), 400

    query = RepairSessionRecord.query.filter_by(user_id=user.id)

    status = request.args.get("status")
    if status:
        query = query.filter(RepairSessionRecord.status == status)

    plan_id = request.args.get("plan_id")
    if plan_id:
        try:
            query = query.filter(
                RepairSessionRecord.plan_id == int(plan_id)
            )
        except ValueError:
            return jsonify({
                "success": False,
                "message": "Invalid plan_id",
            }), 400

    total = query.count()
    sessions = (
        query.order_by(RepairSessionRecord.id.desc())
        .limit(limit)
        .offset(offset)
        .all()
    )

    return jsonify({
        "success": True,
        "count": len(sessions),
        "total": total,
        "sessions": [
            session.to_dict(include_result=False) for session in sessions
        ],
    }), 200


@repair_bp.route("/analytics", methods=["GET"])
@jwt_required()
def repair_analytics():
    user = _current_user()
    if not user or not user.is_active:
        return _auth_error()

    RepairSessionService.mark_interrupted()

    return jsonify({
        "success": True,
        "analytics": RepairAnalyticsService.summarize(user.id),
    }), 200


@repair_bp.route("/iterations/<int:session_id>", methods=["GET"])
@jwt_required()
def get_repair(session_id):
    user = _current_user()
    if not user or not user.is_active:
        return _auth_error()

    record = _owned_session(session_id, user)
    if record is None:
        return jsonify({
            "success": False,
            "message": "Repair session not found",
        }), 404

    return jsonify({
        "success": True,
        "session": record.to_dict(),
    }), 200


@repair_bp.route("/iterations/<int:session_id>/events", methods=["GET"])
@jwt_required()
def repair_events(session_id):
    user = _current_user()
    if not user or not user.is_active:
        return _auth_error()

    record = _owned_session(session_id, user)
    if record is None:
        return jsonify({
            "success": False,
            "message": "Repair session not found",
        }), 404

    events = (
        RepairIterationRecord.query
        .filter_by(session_id=record.id)
        .order_by(RepairIterationRecord.iteration.asc())
        .all()
    )

    return jsonify({
        "success": True,
        "session_id": record.id,
        "status": record.status,
        "events": [event.to_dict() for event in events],
    }), 200


@repair_bp.route("/iterations/<int:session_id>/results", methods=["GET"])
@jwt_required()
def repair_results(session_id):
    user = _current_user()
    if not user or not user.is_active:
        return _auth_error()

    record = _owned_session(session_id, user)
    if record is None:
        return jsonify({
            "success": False,
            "message": "Repair session not found",
        }), 404

    return jsonify({
        "success": True,
        "status": record.status,
        "proposal_id": record.proposal_id,
        "result": record.result or {},
    }), 200


@repair_bp.route("/iterations/<int:session_id>/cancel", methods=["POST"])
@jwt_required()
def cancel_repair(session_id):
    user = _current_user()
    if not user or not user.is_active:
        return _auth_error()

    record = _owned_session(session_id, user)
    if record is None:
        return jsonify({
            "success": False,
            "message": "Repair session not found",
        }), 404

    outcome = RepairSessionService.request_cancel(record.id, user.id)

    return jsonify({"success": True, **outcome}), 200


@repair_bp.route("/iterations/<int:session_id>/resume", methods=["POST"])
@limiter.limit("5 per minute")
@jwt_required()
def resume_repair(session_id):
    user = _current_user()
    if not user or not user.is_active:
        return _auth_error()

    data = request.get_json(silent=True) or {}
    idempotency_key = data.get("idempotency_key")
    if idempotency_key is not None and not isinstance(
        idempotency_key, str
    ):
        return jsonify({
            "success": False,
            "message": "Invalid idempotency_key",
        }), 400

    try:
        outcome = RepairSessionService.resume(
            session_id,
            user.id,
            idempotency_key=idempotency_key,
        )
    except LookupError as error:
        return jsonify({"success": False, "message": str(error)}), 404
    except PermissionError as error:
        return jsonify({"success": False, "message": str(error)}), 403
    except ValueError as error:
        return jsonify({"success": False, "message": str(error)}), 409

    if outcome.get("resumed"):
        _launch(
            session_id,
            user.id,
            start_iteration=outcome.get("start_iteration", 1),
            initial_hint=outcome.get("initial_hint", ""),
        )

    return jsonify({"success": True, **outcome}), 200
