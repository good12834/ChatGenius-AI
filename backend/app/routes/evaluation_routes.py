import logging

from flask import Blueprint, jsonify, request
from flask_jwt_extended import get_jwt_identity, jwt_required

from extensions import db
from app.agents.evaluation import (
    DEFAULT_SCENARIOS,
    MAX_SCENARIOS_PER_RUN,
    AgentEvaluationRunner,
)
from app.models import Conversation, User

evaluation_bp = Blueprint(
    "agent_evaluation",
    __name__,
    url_prefix="/api/agent/evaluation",
)

logger = logging.getLogger(__name__)


def _current_user():
    try:
        user_id = int(get_jwt_identity())
    except (TypeError, ValueError):
        return None
    return db.session.get(User, user_id)


@evaluation_bp.route("/scenarios", methods=["GET"])
@jwt_required()
def list_evaluation_scenarios():
    user = _current_user()
    if not user or not user.is_active:
        return jsonify({
            "success": False,
            "message": "User not found or inactive",
        }), 401

    return jsonify({
        "success": True,
        "max_scenarios_per_run": MAX_SCENARIOS_PER_RUN,
        "scenarios": [scenario.to_dict() for scenario in DEFAULT_SCENARIOS],
    }), 200


@evaluation_bp.route("/run", methods=["POST"])
@jwt_required()
def run_evaluation():
    """Run evaluation scenarios in a conversation owned by the caller."""
    user = _current_user()
    if not user or not user.is_active:
        return jsonify({
            "success": False,
            "message": "User not found or inactive",
        }), 401

    data = request.get_json(silent=True) or {}

    conversation_id = data.get("conversation_id")
    if not isinstance(conversation_id, int) or isinstance(
        conversation_id, bool
    ):
        return jsonify({
            "success": False,
            "message": "A valid conversation_id is required",
        }), 400

    conversation = Conversation.query.filter_by(
        id=conversation_id, user_id=user.id
    ).first()
    if not conversation:
        return jsonify({
            "success": False,
            "message": "Conversation not found",
        }), 404

    scenario_ids = data.get("scenario_ids")
    if scenario_ids is not None:
        if not isinstance(scenario_ids, list) or any(
            not isinstance(item, str) for item in scenario_ids
        ):
            return jsonify({
                "success": False,
                "message": "scenario_ids must be a list of strings",
            }), 400
        if len(scenario_ids) > MAX_SCENARIOS_PER_RUN:
            return jsonify({
                "success": False,
                "message": "Too many scenarios requested",
            }), 400

    limit = data.get("limit")
    if limit is not None and (
        not isinstance(limit, int) or isinstance(limit, bool)
    ):
        return jsonify({
            "success": False,
            "message": "limit must be an integer",
        }), 400

    requested_model = data.get("model", "agent")
    if not isinstance(requested_model, str) or not requested_model.strip():
        return jsonify({
            "success": False,
            "message": "Invalid model",
        }), 400

    try:
        report = AgentEvaluationRunner().run(
            user=user,
            conversation_id=conversation.id,
            scenario_ids=scenario_ids,
            limit=limit,
            requested_model=requested_model.strip(),
        )
    except Exception:
        logger.exception("Agent evaluation run failed")
        return jsonify({
            "success": False,
            "message": "The evaluation could not be completed.",
        }), 503

    return jsonify({
        **report.to_dict(),
        "conversation_id": conversation.id,
    }), 200
