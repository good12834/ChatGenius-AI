import logging

from flask import Blueprint, jsonify, request
from flask_jwt_extended import jwt_required, get_jwt_identity

from app.extensions import db
from app.agents.ai_router import AIRouter, SUPPORTED_PROVIDERS
from app.models import User

hybrid_bp = Blueprint("hybrid", __name__)

logger = logging.getLogger(__name__)

MAX_PROMPT_CHARS = 12000


@hybrid_bp.route("/hybrid/chat", methods=["POST"])
@jwt_required()
def hybrid_chat():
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

    data = request.get_json(silent=True) or {}
    prompt = data.get("prompt", "")
    provider = data.get("provider", "auto")

    if not isinstance(prompt, str):
        return jsonify({
            "success": False,
            "message": "Prompt must be text."
        }), 400

    prompt = prompt.strip()
    if not prompt:
        return jsonify({
            "success": False,
            "message": "Prompt is required."
        }), 400

    if len(prompt) > MAX_PROMPT_CHARS:
        return jsonify({
            "success": False,
            "message": "Prompt is too long."
        }), 400

    if (
        not isinstance(provider, str)
        or provider.strip().lower() not in SUPPORTED_PROVIDERS
    ):
        return jsonify({
            "success": False,
            "message": "Invalid AI provider."
        }), 400

    try:
        result = AIRouter.route_request(prompt, provider)
    except ValueError as error:
        return jsonify({
            "success": False,
            "message": str(error)
        }), 400
    except Exception as error:
        logger.warning(
            "Hybrid AI request failed (%s)",
            type(error).__name__,
        )
        return jsonify({
            "success": False,
            "message": (
                "The AI provider could not answer. Check that Ollama is "
                "running and the Gemini API key is configured."
            )
        }), 503

    return jsonify(result), 200
