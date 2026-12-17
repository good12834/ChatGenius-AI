"""Authenticated API for discovering and executing AI tools."""

import uuid

from flask import Blueprint, jsonify, request
from flask_jwt_extended import get_jwt_identity, jwt_required

from app.extensions import db
from app.models import Conversation
from app.services.tool_execution_service import ToolExecutionService
from app.tools.tool_registry import execute_tool, get_tool, list_tools

tool_bp = Blueprint("tools", __name__, url_prefix="/api/tools")

# Pending write-action confirmations awaiting user approval. Keyed by a
# client-issued confirmation id. In production this should be backed by a
# short-lived store (Redis/database) shared across workers.
_pending_confirmations = {}


def current_user_id():
    try:
        return int(get_jwt_identity())
    except (TypeError, ValueError):
        return None


@tool_bp.get("")
@jwt_required()
def get_tools():
    user_id = current_user_id()
    if user_id is None:
        return jsonify({"success": False, "message": "Invalid user identity."}), 401

    return jsonify({"success": True, "tools": list_tools()}), 200


@tool_bp.post("/confirm")
@jwt_required()
def confirm_tool():
    """Request approval for a tool that requires confirmation.

    Validates the call against the registry (the security authority) and
    stores it pending approval. Returns a confirmation id the client can
    submit to ``/tools/execute`` once the user approves.
    """
    user_id = current_user_id()
    if user_id is None:
        return jsonify({"success": False, "message": "Invalid user identity."}), 401

    data = request.get_json(silent=True) or {}
    tool_name = data.get("tool_name")
    arguments = data.get("arguments", {})
    conversation_id = data.get("conversation_id")

    if not isinstance(tool_name, str) or not tool_name.strip():
        return jsonify({"success": False, "message": "tool_name is required."}), 400

    tool = get_tool(tool_name)
    if tool is None:
        return jsonify({"success": False, "message": f"Unknown tool: {tool_name}."}), 400

    if not tool.get("requires_confirmation"):
        return jsonify(
            {"success": False, "message": "This tool does not require confirmation."}
        ), 400

    if not isinstance(arguments, dict):
        return jsonify({"success": False, "message": "arguments must be an object."}), 400

    if conversation_id is not None:
        if not isinstance(conversation_id, int) or isinstance(conversation_id, bool):
            return jsonify(
                {"success": False, "message": "Invalid conversation_id."}
            ), 400
        conversation = Conversation.query.filter_by(
            id=conversation_id,
            user_id=user_id,
        ).first()
        if not conversation:
            return jsonify({"success": False, "message": "Conversation not found."}), 404

    confirmation_id = str(uuid.uuid4())
    _pending_confirmations[confirmation_id] = {
        "user_id": user_id,
        "tool_name": tool_name,
        "arguments": arguments,
        "conversation_id": conversation_id,
    }
    return jsonify(
        {
            "success": True,
            "confirmation_id": confirmation_id,
            "tool_name": tool_name,
            "arguments": arguments,
            "message": f"Approval required before running {tool_name}.",
        }
    ), 200


@tool_bp.post("/execute")
@jwt_required()
def execute_tool_route():
    user_id = current_user_id()
    if user_id is None:
        return jsonify({"success": False, "message": "Invalid user identity."}), 401

    data = request.get_json(silent=True) or {}
    tool_name = data.get("tool_name")
    arguments = data.get("arguments", {})
    conversation_id = data.get("conversation_id")
    confirmation_id = data.get("confirmation_id")

    # A confirmation-gated write action: look up the previously approved
    # call and execute it with the stored arguments.
    if confirmation_id:
        pending = _pending_confirmations.get(confirmation_id)
        if not pending:
            return jsonify(
                {"success": False, "message": "Confirmation not found or expired."}
            ), 404
        if pending["user_id"] != user_id:
            return jsonify(
                {"success": False, "message": "Confirmation does not belong to this user."}
            ), 403
        tool_name = pending["tool_name"]
        arguments = pending["arguments"]
        conversation_id = pending["conversation_id"]
        del _pending_confirmations[confirmation_id]

    if not isinstance(tool_name, str) or not tool_name.strip():
        return jsonify({"success": False, "message": "tool_name is required."}), 400

    if not isinstance(arguments, dict):
        return jsonify({"success": False, "message": "arguments must be an object."}), 400

    if conversation_id is not None:
        if not isinstance(conversation_id, int) or isinstance(conversation_id, bool):
            return jsonify(
                {"success": False, "message": "Invalid conversation_id."}
            ), 400
        conversation = Conversation.query.filter_by(
            id=conversation_id,
            user_id=user_id,
        ).first()
        if not conversation:
            return jsonify({"success": False, "message": "Conversation not found."}), 404

    result = ToolExecutionService.execute(
        user_id=user_id,
        tool_name=tool_name,
        arguments=arguments,
        conversation_id=conversation_id,
    )

    status = 200 if result.get("success") else 400
    return jsonify(result), status
