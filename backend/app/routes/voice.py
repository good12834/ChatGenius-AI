from flask import Blueprint, request, jsonify, Response
from flask_jwt_extended import jwt_required, get_jwt_identity

from app.extensions import db
from app.models import User
from app.services.speech_service import speak_text, transcribe_audio

voice_bp = Blueprint(
    "voice",
    __name__,
    url_prefix="/api/voice"
)


def get_current_user():
    try:
        user_id = int(get_jwt_identity())
    except (TypeError, ValueError):
        return None

    return db.session.get(User, user_id)


@voice_bp.route("/transcribe", methods=["POST"])
@jwt_required()
def transcribe():
    user = get_current_user()
    if not user or not user.is_active:
        return jsonify({
            "success": False,
            "message": "User not found or inactive"
        }), 401

    audio_file = request.files.get("audio") or request.files.get("file")
    if not audio_file:
        return jsonify({
            "success": False,
            "message": "Audio file is required"
        }), 400

    try:
        text = transcribe_audio(audio_file)
        return jsonify({
            "success": True,
            "text": text
        }), 200
    except ValueError as err:
        return jsonify({
            "success": False,
            "message": str(err)
        }), 400
    except NotImplementedError as err:
        return jsonify({
            "success": False,
            "message": str(err)
        }), 501
    except Exception:
        return jsonify({
            "success": False,
            "message": "Audio transcription failed"
        }), 500


@voice_bp.route("/speak", methods=["POST"])
@jwt_required()
def speak():
    user = get_current_user()
    if not user or not user.is_active:
        return jsonify({
            "success": False,
            "message": "User not found or inactive"
        }), 401

    data = request.get_json(silent=True) or {}
    text = data.get("text")

    try:
        audio_bytes, mimetype = speak_text(text)
        return Response(
            audio_bytes,
            mimetype=mimetype,
            headers={"Cache-Control": "no-store"}
        )
    except ValueError as err:
        return jsonify({
            "success": False,
            "message": str(err)
        }), 400
    except Exception:
        return jsonify({
            "success": False,
            "message": "Text-to-speech synthesis failed"
        }), 500
