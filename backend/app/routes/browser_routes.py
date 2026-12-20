"""Browser session API for the Browser & Computer Use Agent."""

import logging

from flask import Blueprint, jsonify, request
from flask_jwt_extended import get_jwt_identity, jwt_required

from app.services.browser.agent_service import (
    BrowserAgentService,
    BrowserTaskControl,
)
from app.services.browser.session_manager import BrowserSessionManager
from app.models import User
from extensions import db, limiter
browser_bp = Blueprint(
    "browser", __name__, url_prefix="/api/browser"
)

logger = logging.getLogger(__name__)

SUPPORTED_DRIVERS = ("auto", "http", "playwright")


def _current_user():
    try:
        user_id = int(get_jwt_identity())
    except (TypeError, ValueError):
        return None
    return db.session.get(User, user_id)


def _auth_error():
    return jsonify({
        "success": False,
        "message": "User not found or inactive",
    }), 401


def _approval_callback(user, conversation_id):
    """Block on the existing human-approval registry for sensitive actions."""
    from app.services.approval_service import ApprovalService

    def approve(details):
        if not ApprovalService.enabled():
            return False

        payload = ApprovalService.open_request(
            user_id=user.id,
            tool_name=f"browser_{details.get('action', 'action')}",
            arguments=details.get("arguments") or {},
            conversation_id=conversation_id,
        )
        outcome = ApprovalService.wait_for(payload["approval_id"])
        return bool(outcome.get("approved"))

    return approve


@browser_bp.route("/sessions", methods=["POST"])
@limiter.limit("10 per minute")
@jwt_required()
def create_session():
    user = _current_user()
    if not user or not user.is_active:
        return _auth_error()

    data = request.get_json(silent=True) or {}

    conversation_id = data.get("conversation_id")
    if conversation_id is not None and (
        not isinstance(conversation_id, int)
        or isinstance(conversation_id, bool)
    ):
        return jsonify({
            "success": False,
            "message": "Invalid conversation_id",
        }), 400

    from flask import current_app

    driver_kind = data.get("driver", "auto")
    if driver_kind not in SUPPORTED_DRIVERS:
        return jsonify({
            "success": False,
            "message": "driver must be auto, http or playwright",
        }), 400

    worker_url = str(current_app.config.get("BROWSER_WORKER_URL") or "").strip()
    allow_local = bool(
        current_app.config.get("BROWSER_ALLOW_LOCAL_DRIVER", True)
    )

    if worker_url:
        # Production path: the browser runs in the isolated worker.
        from app.services.browser.remote_driver import RemoteBrowserDriver

        driver = RemoteBrowserDriver(
            worker_url,
            timeout=int(
                current_app.config.get("BROWSER_WORKER_TIMEOUT", 120)
            ),
            user_id=user.id,
        )
    elif allow_local:
        # Development path: the user's own browser (not an isolation
        # boundary).
        from app.services.browser.driver import create_driver

        driver = create_driver(
            driver_kind, interactive=(driver_kind == "playwright")
        )
    else:
        return jsonify({
            "success": False,
            "message": (
                "An isolated browser worker is required. Set "
                "BROWSER_WORKER_URL or enable BROWSER_ALLOW_LOCAL_DRIVER for "
                "controlled development."
            ),
        }), 503

    session = BrowserSessionManager.create(
        user.id, conversation_id, driver=driver
    )

    return jsonify({
        "success": True,
        "session": session.to_dict(),
    }), 201


@browser_bp.route("/sessions", methods=["GET"])
@jwt_required()
def list_sessions():
    user = _current_user()
    if not user or not user.is_active:
        return _auth_error()

    sessions = BrowserSessionManager.list(user.id)
    return jsonify({
        "success": True,
        "count": len(sessions),
        "sessions": sessions,
    }), 200


@browser_bp.route("/sessions/<session_id>", methods=["GET"])
@jwt_required()
def get_session(session_id):
    user = _current_user()
    if not user or not user.is_active:
        return _auth_error()

    session = BrowserSessionManager.get(session_id, user.id)
    if session is None:
        return jsonify({
            "success": False,
            "message": "Browser session not found",
        }), 404

    return jsonify({
        "success": True,
        "session": session.to_dict(include_history=True),
    }), 200


@browser_bp.route("/sessions/<session_id>", methods=["DELETE"])
@jwt_required()
def close_session(session_id):
    user = _current_user()
    if not user or not user.is_active:
        return _auth_error()

    if not BrowserSessionManager.close(session_id, user.id):
        return jsonify({
            "success": False,
            "message": "Browser session not found",
        }), 404

    return jsonify({"success": True, "closed": session_id}), 200


@browser_bp.route("/sessions/<session_id>/actions", methods=["POST"])
@limiter.limit("30 per minute")
@jwt_required()
def run_actions(session_id):
    user = _current_user()
    if not user or not user.is_active:
        return _auth_error()

    session = BrowserSessionManager.get(session_id, user.id)
    if session is None:
        return jsonify({
            "success": False,
            "message": "Browser session not found",
        }), 404

    data = request.get_json(silent=True) or {}
    actions = data.get("actions")
    if not isinstance(actions, list):
        return jsonify({
            "success": False,
            "message": "actions must be a list",
        }), 400

    cancel_event = BrowserTaskControl.register(session.session_id)
    try:
        outcome = BrowserAgentService.execute(
            session,
            actions,
            approval_fn=_approval_callback(
                user, session.conversation_id
            ),
            cancel_event=cancel_event,
        )
    finally:
        BrowserTaskControl.release(session.session_id)

    return jsonify({
        "success": outcome["success"],
        **outcome,
    }), 200 if outcome["success"] else 409


@browser_bp.route("/sessions/<session_id>/cancel", methods=["POST"])
@jwt_required()
def cancel_actions(session_id):
    user = _current_user()
    if not user or not user.is_active:
        return _auth_error()

    session = BrowserSessionManager.get(session_id, user.id)
    if session is None:
        return jsonify({
            "success": False,
            "message": "Browser session not found",
        }), 404

    signalled = BrowserTaskControl.cancel(session.session_id)
    return jsonify({
        "success": True,
        "signalled": signalled,
    }), 200


@browser_bp.route("/sessions/<session_id>/recover", methods=["POST"])
@limiter.limit("10 per minute")
@jwt_required()
def recover_session(session_id):
    """Recreate the browser for a persisted session (never restores state)."""
    user = _current_user()
    if not user or not user.is_active:
        return _auth_error()

    session = BrowserSessionManager.recover(session_id, user.id)
    if session is None:
        return jsonify({
            "success": False,
            "message": "Browser session cannot be recovered",
        }), 404

    return jsonify({
        "success": True,
        "session": session.to_dict(include_history=True),
        "message": (
            "The browser was recreated and the URL reopened. Tabs, form "
            "entries and page state are not restored; authenticate again if "
            "the page requires it."
        ),
    }), 200


@browser_bp.route("/sessions/<session_id>/history", methods=["GET"])
@jwt_required()
def session_history(session_id):
    user = _current_user()
    if not user or not user.is_active:
        return _auth_error()

    session = BrowserSessionManager.get(session_id, user.id)
    if session is None:
        return jsonify({
            "success": False,
            "message": "Browser session not found",
        }), 404

    return jsonify({
        "success": True,
        "session_id": session.session_id,
        "history": list(session.history),
    }), 200
