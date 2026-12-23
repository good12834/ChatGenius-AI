import json
import logging
import re

from flask import (
    Blueprint,
    Response,
    current_app,
    jsonify,
    request,
    stream_with_context,
)
from flask_jwt_extended import get_jwt_identity, jwt_required

from app.extensions import db
from app.models import User
from app.services.chat_orchestrator import ChatOrchestrator

unified_chat_bp = Blueprint(
    "unified_chat",
    __name__,
    url_prefix="/api/chat",
)

SUPPORTED_MODES = ("auto", "local", "cloud", "web", "research", "agent")

logger = logging.getLogger(__name__)

MAX_MESSAGE_CHARS = 50000


def _current_user():
    try:
        user_id = int(get_jwt_identity())
    except (TypeError, ValueError):
        return None
    return db.session.get(User, user_id)


def _validate(data):
    conversation_id = data.get("conversation_id")
    if not isinstance(conversation_id, int) or isinstance(conversation_id, bool):
        return None, "A valid conversation_id is required"

    message = data.get("message")
    if not isinstance(message, str) or not message.strip():
        return None, "Message is required"

    message = message.strip()
    if len(message) > MAX_MESSAGE_CHARS:
        return None, "Message is too long"

    # Accept mode (preferred), provider, or model for backward compatibility.
    explicit_mode = data.get("mode")
    if explicit_mode is None:
        explicit_mode = data.get("provider")

    if explicit_mode is not None:
        if not isinstance(explicit_mode, str) or not explicit_mode.strip():
            return None, "Invalid mode"
        mode = explicit_mode.strip().lower()
        if mode not in SUPPORTED_MODES and mode not in ("ollama", "gemini"):
            return None, (
                "Invalid mode. Use 'auto', 'local', 'cloud', 'web', "
                "'research', or 'agent'."
            )
    else:
        raw_model = data.get("requested_model")
        if raw_model is None:
            raw_model = data.get("model", "auto")
        if not isinstance(raw_model, str) or not raw_model.strip():
            return None, "Invalid model"
        mode = raw_model.strip()
        if len(mode) > 128:
            return None, "Invalid model"

    file_ids = data.get("file_ids") or []
    if not isinstance(file_ids, list) or any(
        not isinstance(file_id, int) or isinstance(file_id, bool)
        for file_id in file_ids
    ):
        return None, "Invalid file_ids"

    return {
        "conversation_id": conversation_id,
        "message": message,
        "mode": mode,
        "file_ids": file_ids,
    }, None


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


@unified_chat_bp.route("", methods=["POST"])
@unified_chat_bp.route("/", methods=["POST"])
@unified_chat_bp.route("/message", methods=["POST"])
@jwt_required()
def unified_chat():
    """One endpoint for every question: chat, code, search, research, files."""
    user = _current_user()
    if not user or not user.is_active:
        return jsonify({
            "success": False,
            "message": "User not found or inactive"
        }), 401

    data = request.get_json(silent=True) or {}
    values, error = _validate(data)
    if error:
        return jsonify({"success": False, "message": error}), 400

    if data.get("stream") is False:
        try:
            payload = ChatOrchestrator.run(
                user=user,
                conversation_id=values["conversation_id"],
                message=values["message"],
                requested_model=values["mode"],
                file_ids=values["file_ids"],
            )
            return jsonify(payload), 200
        except LookupError as error:
            return jsonify({"success": False, "message": str(error)}), 404
        except ValueError as error:
            return jsonify({"success": False, "message": str(error)}), 400
        except RuntimeError as error:
            # Provider-level errors (Ollama timeout, connection refused, etc.)
            # carry a user-facing message from the service layer. Log only the
            # exception type so raw provider details never reach the logs.
            logger.warning(
                "Unified chat request failed (%s)",
                type(error).__name__,
            )
            return jsonify({"success": False, "message": str(error)}), 503
        except Exception as error:
            logger.warning(
                "Unified chat request failed (%s)",
                type(error).__name__,
            )
            return jsonify({
                "success": False,
                "message": (
                    "The AI provider could not answer. Check that Ollama is "
                    "running and the Gemini API key is configured."
                )
            }), 503

    try:
        events = ChatOrchestrator.stream(
            user=user,
            conversation_id=values["conversation_id"],
            message=values["message"],
            requested_model=values["mode"],
            file_ids=values["file_ids"],
        )
    except LookupError as error:
        return jsonify({"success": False, "message": str(error)}), 404
    except ValueError as error:
        return jsonify({"success": False, "message": str(error)}), 400
    except Exception as error:
        logger.warning(
            "Unified chat stream initialization failed (%s)",
            type(error).__name__,
        )
        return jsonify({
            "success": False,
            "message": (
                "The AI provider could not answer. Check that Ollama is "
                "running and the Gemini API key is configured."
            )
        }), 503

    return _sse_stream(events)


@unified_chat_bp.route("/agent", methods=["POST"])
@unified_chat_bp.route("/agent/chat", methods=["POST"])
@jwt_required()
def agent_chat():
    """Dedicated Agent Core endpoint (streaming SSE by default)."""
    from app.agents.orchestrator import AgentOrchestrator

    user = _current_user()
    if not user or not user.is_active:
        return jsonify({
            "success": False,
            "message": "User not found or inactive"
        }), 401

    data = request.get_json(silent=True) or {}
    values, error = _validate(data)
    if error:
        return jsonify({"success": False, "message": error}), 400

    orchestrator = AgentOrchestrator(
        use_model_planner=bool(
            current_app.config.get("AGENT_MODEL_PLANNING", False)
        )
    )
    if data.get("stream") is False:
        try:
            payload = orchestrator.run(
                user=user,
                conversation_id=values["conversation_id"],
                message=values["message"],
                requested_model="agent",
                file_ids=values["file_ids"],
                allow_approval=True,
            )
            return jsonify(payload), 200
        except LookupError as error:
            return jsonify({"success": False, "message": str(error)}), 404
        except ValueError as error:
            return jsonify({"success": False, "message": str(error)}), 400
        except RuntimeError as error:
            logger.warning(
                "Agent chat request failed (%s)",
                type(error).__name__,
            )
            return jsonify({"success": False, "message": str(error)}), 503
        except Exception as error:
            logger.warning(
                "Agent chat request failed (%s)",
                type(error).__name__,
            )
            return jsonify({
                "success": False,
                "message": (
                    "The AI provider could not answer. Check that Ollama is "
                    "running and the Gemini API key is configured."
                )
            }), 503

    try:
        events = orchestrator.stream(
            user=user,
            conversation_id=values["conversation_id"],
            message=values["message"],
            requested_model="agent",
            file_ids=values["file_ids"],
            allow_approval=True,
        )
    except LookupError as error:
        return jsonify({"success": False, "message": str(error)}), 404
    except ValueError as error:
        return jsonify({"success": False, "message": str(error)}), 400
    except Exception as error:
        logger.warning(
            "Agent chat stream initialization failed (%s)",
            type(error).__name__,
        )
        return jsonify({
            "success": False,
            "message": (
                "The AI provider could not answer. Check that Ollama is "
                "running and the Gemini API key is configured."
            )
        }), 503

    return _sse_stream(events)
