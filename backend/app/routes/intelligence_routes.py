import logging

from flask import Blueprint, jsonify, request
from flask_jwt_extended import jwt_required, get_jwt_identity

from app.extensions import db
from app.agents.intelligence_router import IntelligenceRouter
from app.models import User

intelligence_bp = Blueprint("intelligence_router", __name__)

logger = logging.getLogger(__name__)

MAX_PROMPT_CHARS = 12000
SUPPORTED_MODES = ("auto", "local", "cloud", "web", "research")


@intelligence_bp.route("/intelligent-chat", methods=["POST"])
@jwt_required()
def intelligent_chat():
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
    mode = data.get("mode", "auto")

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

    if not isinstance(mode, str) or mode not in SUPPORTED_MODES:
        return jsonify({
            "success": False,
            "message": "Invalid intelligence mode."
        }), 400

    try:
        result = IntelligenceRouter.generate(prompt, mode)
    except ValueError as error:
        return jsonify({
            "success": False,
            "message": str(error)
        }), 400
    except RuntimeError as error:
        return jsonify({
            "success": False,
            "message": str(error)
        }), 503
    except Exception as error:
        logger.warning(
            "Intelligent chat request failed (%s)",
            type(error).__name__,
        )
        return jsonify({
            "success": False,
            "message": (
                "The AI provider could not answer. Check that Ollama is "
                "running and the Gemini API key is configured."
            )
        }), 503

    return jsonify({
        "success": True,
        **result,
    }), 200
