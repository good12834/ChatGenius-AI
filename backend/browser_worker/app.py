"""Isolated browser worker.

Runs the real Playwright browser in its own process/container and exposes a
small HTTP API consumed by
:class:`~app.services.browser.remote_driver.RemoteBrowserDriver`.

This service is intentionally independent of the ChatGenius database and of
the API's configuration: it receives only validated actions.
"""

from __future__ import annotations

import logging
import os
import threading
import uuid
from typing import Any, Callable, Optional

from flask import Flask, jsonify, request

logger = logging.getLogger(__name__)


def create_worker_app(
    driver_factory: Optional[Callable[[], Any]] = None,
    *,
    max_sessions: Optional[int] = None,
) -> Flask:
    from app.services.browser.driver import (
        BrowserActionUnsupported,
        PageSnapshot,
        PlaywrightBrowserDriver,
        perform_driver_action,
    )
    from app.services.browser_service import BrowserError

    app = Flask(__name__)

    sessions = {}
    cancel_events = {}
    lock = threading.Lock()
    capacity = max(
        1,
        int(
            max_sessions
            if max_sessions is not None
            else os.getenv("BROWSER_WORKER_MAX_SESSIONS", "2")
        ),
    )

    def default_factory():
        return PlaywrightBrowserDriver()

    factory = driver_factory or default_factory

    @app.get("/health")
    def health():
        with lock:
            active = len(sessions)
        return jsonify({
            "status": "healthy",
            "sessions": active,
            "capacity": capacity,
        })

    @app.post("/sessions")
    def create_session():
        with lock:
            if len(sessions) >= capacity:
                return jsonify({
                    "success": False,
                    "error": "The browser worker is at capacity.",
                }), 429

        try:
            driver = factory()
        except Exception:
            logger.exception("Could not start the browser driver")
            return jsonify({
                "success": False,
                "error": "The browser could not be started.",
            }), 503

        session_id = f"bw_{uuid.uuid4().hex[:12]}"
        with lock:
            sessions[session_id] = driver
            cancel_events[session_id] = threading.Event()

        return jsonify({"success": True, "session_id": session_id}), 201

    @app.post("/sessions/<session_id>/actions")
    def run_action(session_id):
        with lock:
            driver = sessions.get(session_id)
            event = cancel_events.get(session_id)

        if driver is None:
            return jsonify({
                "success": False,
                "error": "Session not found.",
            }), 404

        if event is not None and event.is_set():
            return jsonify({
                "success": False,
                "error": "The session was cancelled.",
            }), 409

        data = request.get_json(silent=True) or {}
        action = str(data.get("action") or "").strip().lower()
        arguments = data.get("arguments")
        if not isinstance(arguments, dict):
            arguments = {}

        try:
            outcome = perform_driver_action(driver, action, arguments)
        except BrowserActionUnsupported as error:
            return jsonify({"success": False, "error": str(error)}), 409
        except BrowserError as error:
            return jsonify({"success": False, "error": str(error)}), 502
        except ValueError as error:
            return jsonify({"success": False, "error": str(error)}), 400
        except Exception:
            logger.exception("Browser action failed in the worker")
            return jsonify({
                "success": False,
                "error": "The browser action failed.",
            }), 500

        if event is not None and event.is_set():
            return jsonify({
                "success": False,
                "error": "The session was cancelled.",
            }), 409

        if isinstance(outcome, PageSnapshot):
            return jsonify({
                "success": True,
                "outcome": {"snapshot": outcome.to_dict()},
            })

        return jsonify({"success": True, "outcome": outcome or {}})

    @app.post("/sessions/<session_id>/cancel")
    def cancel_session(session_id):
        with lock:
            event = cancel_events.get(session_id)
        if event is None:
            return jsonify({
                "success": False,
                "error": "Session not found.",
            }), 404
        event.set()
        return jsonify({"success": True, "signalled": True})

    @app.delete("/sessions/<session_id>")
    def close_session(session_id):
        with lock:
            driver = sessions.pop(session_id, None)
            cancel_events.pop(session_id, None)

        if driver is None:
            return jsonify({
                "success": False,
                "error": "Session not found.",
            }), 404

        try:
            driver.close()
        except Exception:  # pragma: no cover - defensive
            logger.warning("Could not close the worker driver", exc_info=True)

        return jsonify({"success": True})

    return app


# Importable app for WSGI servers (no driver starts until a session is made).
app = create_worker_app()
