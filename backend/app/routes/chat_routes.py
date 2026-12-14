from flask import Blueprint, request, jsonify
from app.agents.chat_orchestrator import ChatOrchestrator

chat_bp = Blueprint("unified_chat", __name__, url_prefix="/api/chat")
chat_orchestrator = ChatOrchestrator()

SUPPORTED_MODES = ("auto", "local", "cloud", "web", "research")


def _validate_mode(mode):
    """Validate the mode parameter."""
    if mode not in SUPPORTED_MODES:
        return False
    return True


@chat_bp.route("", methods=["POST"])
@chat_bp.route("/", methods=["POST"])
def unified_chat():
    """Unified chat endpoint - single entry point for all chat requests."""
    data = request.get_json(silent=True) or {}
    message = data.get("message", "").strip()
    # Accept mode (preferred), provider, or model for backward compatibility.
    mode = data.get("mode")
    if mode is None:
        mode = data.get("provider")
    if mode is None:
        mode = data.get("model", "auto")

    if not isinstance(mode, str) or not mode.strip():
        mode = "auto"
    mode = mode.strip().lower()

    if not message:
        return jsonify({
            "success": False,
            "message": "Message is required."
        }), 400

    if len(message) > 20000:
        return jsonify({
            "success": False,
            "message": "Message is too long."
        }), 400

    if not _validate_mode(mode):
        return jsonify({
            "success": False,
            "message": "Invalid mode. Use 'auto', 'local', 'cloud', 'web', or 'research'."
        }), 400

    try:
        result = chat_orchestrator.process_message(
            message=message,
            provider=mode,
            history=data.get("history")
        )
        return jsonify(result), 200
    except Exception as e:
        return jsonify({
            "success": False,
            "message": str(e)
        }), 500