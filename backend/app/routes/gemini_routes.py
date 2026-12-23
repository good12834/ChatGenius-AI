import logging

from flask import Blueprint, request, jsonify
from flask_jwt_extended import jwt_required

from app.services.gemini_service import (
    GeminiProviderError,
    GeminiService,
)

logger = logging.getLogger(__name__)

gemini_bp = Blueprint("gemini", __name__)

MAX_PROMPT_CHARS = 4000


@gemini_bp.route("/gemini/test", methods=["POST"])
@jwt_required()
def test_gemini():
    data = request.get_json(silent=True) or {}
    prompt = data.get("prompt", "")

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
            "message": (
                f"Prompt cannot exceed {MAX_PROMPT_CHARS} characters."
            )
        }), 400

    try:
        result = GeminiService.generate_response(prompt)
    except GeminiProviderError:
        return jsonify({
            "success": False,
            "message": "Gemini is temporarily unavailable."
        }), 502
    except RuntimeError as error:
        return jsonify({
            "success": False,
            "message": str(error)
        }), 503
    except Exception as error:
        logger.warning(
            "Unexpected Gemini route error (%s)",
            type(error).__name__,
        )
        return jsonify({
            "success": False,
            "message": "Gemini is temporarily unavailable."
        }), 502

    return jsonify(result), 200
