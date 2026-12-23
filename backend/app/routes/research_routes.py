import logging

from flask import Blueprint, current_app, jsonify, request
from flask_jwt_extended import get_jwt_identity, jwt_required

from app.extensions import db
from app.models import User
from app.services.news_fallback_service import NewsFallbackService
from app.services.research_service import ResearchService
from app.services.weather_fallback_service import (
    WeatherFallbackService,
    is_weather_query,
)

research_bp = Blueprint("research", __name__)

logger = logging.getLogger(__name__)

MAX_PROMPT_CHARS = 12000


def _fallback_report(prompt):
    """Build an explicitly degraded report when grounding is unavailable."""
    if current_app.config.get("WEATHER_FALLBACK_ENABLED", False):
        if is_weather_query(prompt):
            try:
                weather = WeatherFallbackService.generate_response(prompt)
            except Exception as error:
                logger.warning(
                    "Research weather fallback failed (%s)",
                    type(error).__name__,
                )
            else:
                return ResearchService.as_research_report(
                    weather, "weather_data_fallback"
                )

    if current_app.config.get("NEWS_FALLBACK_ENABLED", False):
        try:
            news = NewsFallbackService.generate_response(prompt)
        except Exception as error:
            logger.debug(
                "Research news fallback not applicable (%s)",
                type(error).__name__,
            )
        else:
            return ResearchService.as_research_report(
                news, "news_headlines_fallback"
            )

    try:
        return ResearchService.generate_unverified(prompt)
    except Exception as error:
        logger.warning(
            "Unverified research fallback failed (%s)",
            type(error).__name__,
        )
        return None


@research_bp.route("/research", methods=["POST"])
@jwt_required()
def perform_research():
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

    if not isinstance(prompt, str):
        return jsonify({
            "success": False,
            "message": "Prompt must be text."
        }), 400

    prompt = prompt.strip()
    if not prompt:
        return jsonify({
            "success": False,
            "message": "Research question is required."
        }), 400

    if len(prompt) > MAX_PROMPT_CHARS:
        return jsonify({
            "success": False,
            "message": "Research question is too long."
        }), 400

    try:
        result = ResearchService.research(prompt)
    except RuntimeError as error:
        logger.warning(
            "Research request failed: %s", type(error).__name__
        )

        # Grounded research can be unavailable (quota/billing). Keep the
        # response shape so the UI can show an explicit unverified report
        # instead of a dead end.
        if current_app.config.get("AI_FALLBACK_ENABLED", True):
            result = _fallback_report(prompt)
            if result is not None:
                return jsonify({
                    "success": True,
                    **result,
                }), 200

        return jsonify({
            "success": False,
            "message": (
                "Research is temporarily unavailable. Check that Gemini is "
                "enabled and the API key is configured."
            )
        }), 503
    except Exception as error:
        logger.warning(
            "Research request failed (%s)",
            type(error).__name__,
        )
        return jsonify({
            "success": False,
            "message": "Research is temporarily unavailable."
        }), 503

    return jsonify({
        "success": True,
        **result,
    }), 200
