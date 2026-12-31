from flask import Blueprint, request, jsonify
from flask_jwt_extended import jwt_required, get_jwt_identity
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.extensions import db
from app.models import User, UserSettings

settings_bp = Blueprint("settings", __name__, url_prefix="/api/settings")

VALID_RESPONSE_STYLES = (
    "concise",
    "detailed",
    "friendly",
    "balanced",
    "professional",
)


def get_current_user():
    try:
        user_id = int(get_jwt_identity())
    except (TypeError, ValueError):
        return None

    return db.session.get(User, user_id)


def _get_user_settings(user_id):
    return db.session.scalar(
        select(UserSettings).where(UserSettings.user_id == user_id)
    )


def _get_or_create_settings(user):
    settings = _get_user_settings(user.id)
    if settings:
        return settings

    settings = UserSettings(user_id=user.id)
    db.session.add(settings)
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        settings = _get_user_settings(user.id)
        if not settings:
            raise
    return settings


@settings_bp.route("", methods=["GET"])
@jwt_required()
def get_settings():
    user = get_current_user()
    if not user or not user.is_active:
        return jsonify({
            "success": False,
            "message": "User not found or inactive",
        }), 401

    settings = _get_or_create_settings(user)
    return jsonify({"success": True, "settings": settings.to_dict()}), 200


@settings_bp.route("", methods=["PATCH"])
@jwt_required()
def update_settings():
    user = get_current_user()
    if not user or not user.is_active:
        return jsonify({
            "success": False,
            "message": "User not found or inactive",
        }), 401

    settings = _get_or_create_settings(user)

    data = request.get_json(silent=True) or {}
    if not isinstance(data, dict):
        return jsonify({
            "success": False,
            "message": "Request body must be a JSON object",
        }), 400

    if "language" in data:
        language = data["language"]
        if not isinstance(language, str) or not language.strip():
            return jsonify({
                "success": False,
                "message": "Invalid language",
            }), 400
        settings.language = language.strip()[:10]

    if "response_style" in data:
        response_style = data["response_style"]
        if not isinstance(response_style, str) or response_style not in VALID_RESPONSE_STYLES:
            return jsonify({
                "success": False,
                "message": f"Invalid response style. Choose from: {', '.join(VALID_RESPONSE_STYLES)}",
            }), 400
        settings.response_style = response_style

    if "theme" in data:
        theme = data["theme"]
        if not isinstance(theme, str) or not theme.strip():
            return jsonify({
                "success": False,
                "message": "Invalid theme",
            }), 400
        settings.theme = theme.strip()[:20]

    if "temperature" in data:
        temperature = data["temperature"]
        if not isinstance(temperature, (int, float)) or isinstance(temperature, bool):
            return jsonify({
                "success": False,
                "message": "temperature must be a number",
            }), 400
        settings.temperature = float(temperature)

    if "max_tokens" in data:
        max_tokens = data["max_tokens"]
        if not isinstance(max_tokens, int) or isinstance(max_tokens, bool) or max_tokens < 1:
            return jsonify({
                "success": False,
                "message": "max_tokens must be a positive integer",
            }), 400
        settings.max_tokens = max_tokens

    if "stream_responses" in data:
        stream_responses = data["stream_responses"]
        if not isinstance(stream_responses, bool):
            return jsonify({
                "success": False,
                "message": "stream_responses must be true or false",
            }), 400
        settings.stream_responses = stream_responses

    db.session.commit()

    return jsonify({
        "success": True,
        "settings": settings.to_dict(),
    }), 200
