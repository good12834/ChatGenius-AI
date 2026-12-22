"""Unified multi-domain task API (Phase 12.2).

Classification and plan preview for every domain. Actual execution stays on
the single existing entry point, ``POST /api/agents/chat``.
"""

from __future__ import annotations

import logging
import re

from flask import Blueprint, jsonify, request
from flask_jwt_extended import get_jwt_identity, jwt_required

from app.models import AgentRun, AgentRunTask, User
from app.orchestration import (
    DOMAINS,
    TASK_KINDS,
    AgentCapabilityRegistry,
    DomainClassifier,
    ExecutionPlanBuilder,
)
from app.services.workflow_monitor import WorkflowLiveMonitor
from extensions import db, limiter

unified_bp = Blueprint("unified_tasks", __name__, url_prefix="/api/tasks")

logger = logging.getLogger(__name__)

MAX_MESSAGE_CHARS = 50000
_TASK_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{8,64}$")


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


def _message():
    data = request.get_json(silent=True) or {}
    message = data.get("message")
    if not isinstance(message, str) or not message.strip():
        return None, (jsonify({
            "success": False,
            "message": "Message is required",
        }), 400)
    return message.strip()[:MAX_MESSAGE_CHARS], None


@unified_bp.route("/supported", methods=["GET"])
@jwt_required()
def supported():
    user = _current_user()
    if not user or not user.is_active:
        return _auth_error()

    registry = AgentCapabilityRegistry()

    return jsonify({
        "success": True,
        "domains": list(DOMAINS),
        "task_kinds": list(TASK_KINDS),
        "agents": [entry.to_dict() for entry in registry.all()],
        "domain_map": registry.domain_map(),
        "execution_endpoint": "/api/agents/chat",
    }), 200


@unified_bp.route("/classify", methods=["POST"])
@limiter.limit("60 per minute")
@jwt_required()
def classify():
    user = _current_user()
    if not user or not user.is_active:
        return _auth_error()

    message, error = _message()
    if error:
        return error

    return jsonify({
        "success": True,
        "classification": DomainClassifier.classify(message).to_dict(),
    }), 200


@unified_bp.route("/plan", methods=["POST"])
@limiter.limit("30 per minute")
@jwt_required()
def plan():
    user = _current_user()
    if not user or not user.is_active:
        return _auth_error()

    message, error = _message()
    if error:
        return error

    data = request.get_json(silent=True) or {}
    max_steps = data.get("max_steps", 6)
    if not isinstance(max_steps, int) or isinstance(max_steps, bool):
        return jsonify({
            "success": False,
            "message": "max_steps must be an integer",
        }), 400

    classification = DomainClassifier.classify(message)
    unified_plan = ExecutionPlanBuilder.build(
        message, classification, max_steps=max_steps
    )

    return jsonify({
        "success": True,
        "classification": classification.to_dict(),
        "plan": unified_plan.to_dict(),
    }), 200


def _persisted_workflow(run) -> dict:
    result = dict(run.result or {})
    tasks = (
        AgentRunTask.query.filter_by(run_id=run.id)
        .order_by(AgentRunTask.id.asc())
        .all()
    )
    steps = result.get("steps")
    if not steps:
        steps = [task.to_dict() for task in tasks]
    return {
        "task_id": run.task_id,
        "run_id": run.id,
        "status": run.status,
        "message": run.message,
        "completeness": result.get("completeness"),
        "plan": dict(run.plan or {}),
        "steps": steps,
        "artifacts": result.get("artifacts") or [],
        "artifact_handoffs": result.get("artifact_handoffs") or [],
        "workflow_state": result.get("workflow_state") or {},
        "coordination": result.get("coordination") or {},
        "shared_state": result.get("shared_state") or {},
        "approval_requirements": result.get("approval_requirements") or [],
        "conflicts": (
            (result.get("coordination") or {}).get("conflicts") or []
        ),
        "decisions": (
            (result.get("coordination") or {}).get("decisions") or []
        ),
        "timeline": (
            (result.get("coordination") or {}).get("timeline") or []
        ),
        "result": result,
    }


@unified_bp.route("/workflows", methods=["GET"])
@limiter.limit("60 per minute")
@jwt_required()
def list_workflows():
    user = _current_user()
    if not user or not user.is_active:
        return _auth_error()

    try:
        limit = int(request.args.get("limit", 20))
    except (TypeError, ValueError):
        return jsonify({
            "success": False,
            "message": "Invalid limit",
        }), 400
    limit = max(1, min(50, limit))

    runs = (
        AgentRun.query.filter_by(user_id=user.id)
        .order_by(AgentRun.id.desc())
        .limit(limit)
        .all()
    )
    return jsonify({
        "success": True,
        "count": len(runs),
        "workflows": [
            {
                "task_id": run.task_id,
                "run_id": run.id,
                "status": run.status,
                "message": (run.message or "")[:200],
                "completeness": (run.result or {}).get("completeness"),
                "created_at": (
                    run.created_at.isoformat() if run.created_at else None
                ),
                "completed_at": (
                    run.completed_at.isoformat()
                    if run.completed_at
                    else None
                ),
            }
            for run in runs
        ],
    }), 200


@unified_bp.route("/workflows/<task_id>", methods=["GET"])
@limiter.limit("120 per minute")
@jwt_required()
def get_workflow_status(task_id):
    user = _current_user()
    if not user or not user.is_active:
        return _auth_error()

    if not isinstance(task_id, str) or not _TASK_ID_PATTERN.match(task_id):
        return jsonify({
            "success": False,
            "message": "Invalid task_id",
        }), 400

    live = WorkflowLiveMonitor.snapshot(task_id, user_id=user.id)
    if live is not None:
        return jsonify({
            "success": True,
            "live": True,
            "workflow": live,
        }), 200

    run = (
        AgentRun.query.filter_by(user_id=user.id, task_id=task_id)
        .order_by(AgentRun.id.desc())
        .first()
    )
    if run is None:
        return jsonify({
            "success": False,
            "message": "Workflow not found",
        }), 404

    return jsonify({
        "success": True,
        "live": False,
        "workflow": _persisted_workflow(run),
    }), 200
