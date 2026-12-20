"""REST API for persisted Agent Core tasks and checkpoint recovery."""

from __future__ import annotations

import json
import logging

from flask import (
    Blueprint,
    Response,
    current_app,
    jsonify,
    request,
    stream_with_context,
)
from flask_jwt_extended import get_jwt_identity, jwt_required

from app.agents.task_persistence import (
    RECOVERABLE_TASK_STATUSES,
    TASK_CANCELLED,
    TaskPersistence,
)
from app.extensions import db
from app.models import User

agent_tasks_bp = Blueprint(
    "agent_tasks",
    __name__,
    url_prefix="/api/agent/tasks",
)

logger = logging.getLogger(__name__)


def _current_user():
    try:
        user_id = int(get_jwt_identity())
    except (TypeError, ValueError):
        return None
    return db.session.get(User, user_id)


def _truthy(value: str | None) -> bool:
    return str(value or "").strip().lower() in ("1", "true", "yes", "on")


def _int_arg(name: str, default=None):
    raw = request.args.get(name)
    if raw is None or raw == "":
        return default, None
    try:
        return int(raw), None
    except (TypeError, ValueError):
        return None, f"Invalid {name}"


def _sse_stream(events):
    @stream_with_context
    def generate():
        for name, payload in events:
            yield f"event: {name}\ndata: {json.dumps(payload)}\n\n"

    return Response(
        generate(),
        mimetype="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


def _persistence_unavailable_response():
    return jsonify({
        "success": False,
        "message": "Agent task persistence is disabled.",
    }), 503


@agent_tasks_bp.route("", methods=["GET"])
@agent_tasks_bp.route("/", methods=["GET"])
@jwt_required()
def list_agent_tasks():
    user = _current_user()
    if not user or not user.is_active:
        return jsonify({
            "success": False,
            "message": "User not found or inactive",
        }), 401

    conversation_id, error = _int_arg("conversation_id")
    if error:
        return jsonify({"success": False, "message": error}), 400
    limit, error = _int_arg("limit", 50)
    if error:
        return jsonify({"success": False, "message": error}), 400
    offset, error = _int_arg("offset", 0)
    if error:
        return jsonify({"success": False, "message": error}), 400

    status = request.args.get("status")
    recoverable_only = _truthy(request.args.get("recoverable")) or _truthy(
        request.args.get("recoverable_only")
    )

    if not TaskPersistence.persistence_enabled():
        return _persistence_unavailable_response()

    if recoverable_only:
        if not TaskPersistence.recovery_enabled():
            return jsonify({
                "success": False,
                "message": "Checkpoint recovery is disabled.",
            }), 403
        if _truthy(request.args.get("stale")):
            stale_after = request.args.get("stale_after_seconds")
            try:
                stale_after = (
                    int(stale_after) if stale_after not in (None, "") else None
                )
            except ValueError:
                return jsonify({
                    "success": False,
                    "message": "Invalid stale_after_seconds",
                }), 400
            TaskPersistence.mark_stale_tasks(
                stale_after_seconds=stale_after,
                user_id=user.id,
            )
        tasks = TaskPersistence.recoverable_tasks(
            user_id=user.id,
            conversation_id=conversation_id,
            limit=limit or 100,
        )
    else:
        tasks = TaskPersistence.list_tasks(
            user_id=user.id,
            conversation_id=conversation_id,
            status=status,
            recoverable_only=False,
            limit=limit or 50,
            offset=offset or 0,
        )

    return jsonify({
        "success": True,
        "count": len(tasks),
        "tasks": [
            task.to_dict(include_result=False) for task in tasks
        ],
    }), 200


@agent_tasks_bp.route("/<task_id>", methods=["GET"])
@jwt_required()
def get_agent_task(task_id):
    user = _current_user()
    if not user or not user.is_active:
        return jsonify({
            "success": False,
            "message": "User not found or inactive",
        }), 401
    if not TaskPersistence.persistence_enabled():
        return _persistence_unavailable_response()

    task = TaskPersistence.get_task(task_id, user_id=user.id)
    if task is None:
        return jsonify({
            "success": False,
            "message": "Agent task not found",
        }), 404

    include_checkpoints = _truthy(request.args.get("include_checkpoints"))
    include_result = not _truthy(request.args.get("exclude_result"))
    return jsonify({
        "success": True,
        "task": task.to_dict(
            include_checkpoints=include_checkpoints,
            include_result=include_result,
        ),
    }), 200


@agent_tasks_bp.route("/<task_id>/checkpoints", methods=["GET"])
@jwt_required()
def list_agent_task_checkpoints(task_id):
    user = _current_user()
    if not user or not user.is_active:
        return jsonify({
            "success": False,
            "message": "User not found or inactive",
        }), 401
    if not TaskPersistence.persistence_enabled():
        return _persistence_unavailable_response()

    task = TaskPersistence.get_task(task_id, user_id=user.id)
    if task is None:
        return jsonify({
            "success": False,
            "message": "Agent task not found",
        }), 404

    include_state = _truthy(request.args.get("include_state"))
    limit, error = _int_arg("limit")
    if error:
        return jsonify({"success": False, "message": error}), 400
    checkpoints = TaskPersistence.list_checkpoints(
        task,
        limit=limit,
        ascending=not _truthy(request.args.get("descending")),
        include_state=include_state,
    )
    return jsonify({
        "success": True,
        "task_id": task.id,
        "count": len(checkpoints),
        "checkpoints": checkpoints,
    }), 200


@agent_tasks_bp.route("/<task_id>/resume", methods=["POST"])
@agent_tasks_bp.route("/<task_id>/recover", methods=["POST"])
@jwt_required()
def resume_agent_task(task_id):
    user = _current_user()
    if not user or not user.is_active:
        return jsonify({
            "success": False,
            "message": "User not found or inactive",
        }), 401
    if not TaskPersistence.persistence_enabled():
        return _persistence_unavailable_response()
    if not TaskPersistence.recovery_enabled():
        return jsonify({
            "success": False,
            "message": "Checkpoint recovery is disabled.",
        }), 403

    task = TaskPersistence.get_task(task_id, user_id=user.id)
    if task is None:
        return jsonify({
            "success": False,
            "message": "Agent task not found",
        }), 404
    if task.status not in RECOVERABLE_TASK_STATUSES:
        return jsonify({
            "success": False,
            "message": (
                "Agent task cannot be resumed from status "
                f"'{task.status}'"
            ),
        }), 409

    from app.agents.orchestrator import AgentOrchestrator

    data = request.get_json(silent=True) or {}
    orchestrator = AgentOrchestrator(
        use_model_planner=bool(
            current_app.config.get("AGENT_MODEL_PLANNING", False)
        )
    )
    if _truthy(data.get("stream")):
        try:
            events = orchestrator.stream_resume(
                user=user, task_id=task.id
            )
        except LookupError as error:
            return jsonify({"success": False, "message": str(error)}), 404
        except ValueError as error:
            return jsonify({"success": False, "message": str(error)}), 409
        except Exception:
            logger.exception("Agent task resume stream failed")
            return jsonify({
                "success": False,
                "message": "Could not resume the agent task.",
            }), 503
        return _sse_stream(events)

    try:
        payload = orchestrator.resume_task(user=user, task_id=task.id)
        return jsonify(payload), 200
    except LookupError as error:
        return jsonify({"success": False, "message": str(error)}), 404
    except ValueError as error:
        return jsonify({"success": False, "message": str(error)}), 409
    except RuntimeError as error:
        logger.exception("Agent task resume failed")
        return jsonify({"success": False, "message": str(error)}), 503
    except Exception:
        logger.exception("Agent task resume failed")
        return jsonify({
            "success": False,
            "message": "Could not resume the agent task.",
        }), 503


@agent_tasks_bp.route("/<task_id>/cancel", methods=["POST"])
@jwt_required()
def cancel_agent_task(task_id):
    user = _current_user()
    if not user or not user.is_active:
        return jsonify({
            "success": False,
            "message": "User not found or inactive",
        }), 401
    if not TaskPersistence.persistence_enabled():
        return _persistence_unavailable_response()

    task = TaskPersistence.get_task(task_id, user_id=user.id)
    if task is None:
        return jsonify({
            "success": False,
            "message": "Agent task not found",
        }), 404
    if task.status not in RECOVERABLE_TASK_STATUSES:
        return jsonify({
            "success": False,
            "message": (
                "Agent task cannot be cancelled from status "
                f"'{task.status}'"
            ),
        }), 409

    state = TaskPersistence.latest_state(task) or {}
    if not isinstance(state, dict):
        state = {}
    state = dict(state)
    state.update({
        "task_status": TASK_CANCELLED,
        "loop_status": "cancelled",
        "stop_reason": "Cancelled by user.",
        "cancelled_by": "user",
    })
    TaskPersistence.save_checkpoint(
        task,
        state,
        phase="cancelled",
        status=TASK_CANCELLED,
        summary="cancelled by user",
    )
    TaskPersistence.update_task(
        task,
        status=TASK_CANCELLED,
        error_message="Cancelled by user.",
        details={"cancelled_by": "user"},
    )
    refreshed = TaskPersistence.get_task(task.id, user_id=user.id)
    return jsonify({
        "success": True,
        "task": refreshed.to_dict(include_result=False) if refreshed else None,
    }), 200


@agent_tasks_bp.route("/<task_id>", methods=["DELETE"])
@jwt_required()
def delete_agent_task(task_id):
    user = _current_user()
    if not user or not user.is_active:
        return jsonify({
            "success": False,
            "message": "User not found or inactive",
        }), 401
    if not TaskPersistence.persistence_enabled():
        return _persistence_unavailable_response()

    deleted = TaskPersistence.delete_task(task_id, user_id=user.id)
    if not deleted:
        return jsonify({
            "success": False,
            "message": "Agent task not found",
        }), 404
    return jsonify({"success": True, "task_id": task_id}), 200
