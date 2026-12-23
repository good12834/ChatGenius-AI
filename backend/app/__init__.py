

import re

from flask import Flask, jsonify
from flask_cors import CORS

from config import Config
from extensions import db, migrate, jwt, limiter
from app.routes.conversations import conversations_bp


class NormalizePathMiddleware:
    """Clean up malformed request paths before routing.

    Some clients build URLs from a base that contains stray whitespace or a
    trailing slash, producing paths such as ``/%20/api/chat//regenerate``.
    Flask matches routes before ``before_request`` hooks run, so the cleanup
    has to happen at the WSGI layer to turn those into a normal path.
    """

    _WHITESPACE = re.compile(r"\s+")
    _MULTIPLE_SLASHES = re.compile(r"/{2,}")

    def __init__(self, app):
        self.app = app

    def __call__(self, environ, start_response):
        path = environ.get("PATH_INFO", "")

        # PATH_INFO is normally already decoded, but tolerate clients that
        # still send encoded whitespace or slashes.
        if "%" in path:
            path = (
                path.replace("%20", " ")
                .replace("%2F", "/")
                .replace("%2f", "/")
            )

        normalized = self._WHITESPACE.sub("", path)
        normalized = self._MULTIPLE_SLASHES.sub("/", normalized)

        if normalized != environ.get("PATH_INFO", ""):
            environ["PATH_INFO"] = normalized

        return self.app(environ, start_response)


def create_app():
    app = Flask(__name__)
    app.register_blueprint(conversations_bp)

    app.config.from_object(Config)

    @app.errorhandler(413)
    def file_too_large(error):
        return jsonify({
            "success": False,
            "message": "File is too large. Maximum upload size is 10 MB."
        }), 413

    CORS(
        app,
        resources={
            r"/api/*": {
                "origins": ["http://localhost:5173"],
                "allow_headers": ["Content-Type", "Authorization"],
                "methods": ["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]
            }
        }
    )

    db.init_app(app)
    migrate.init_app(app, db)
    jwt.init_app(app)
    limiter.init_app(app)

    # Phase 12.7.4: app-local provider circuit breakers and health counters.
    from app.services.provider_resilience import init_provider_resilience
    init_provider_resilience(app)

    # Import models so migrations can discover them.
    from app import models as _models  # noqa: F401
    from app.models import TokenBlocklist

    # Register health routes.
    from app.routes.health import health_bp
    app.register_blueprint(
        health_bp,
        url_prefix="/api"
    )

    # Register authentication routes.
    from app.routes.auth import auth_bp
    app.register_blueprint(
        auth_bp,
        url_prefix="/api/auth"
    )

    # Register chat routes (Phase 7.10.1 unified API).
    from app.routes.chat import chat_bp
    app.register_blueprint(chat_bp)

    # Register Phase 7.10 unified chat controller (auth + SSE + orchestrator).
    from app.routes.chat_controller import unified_chat_bp
    app.register_blueprint(unified_chat_bp)

    # Register Phase 7 routes (uploads, documents, memory, voice).
    from app.routes.uploads import uploads_bp
    from app.routes.documents import documents_bp
    from app.routes.document_processing import document_processing_bp
    from app.routes.document_chat import document_chat_bp
    from app.routes.memory import memory_bp
    from app.routes.settings import settings_bp
    from app.routes.tool_routes import tool_bp
    from app.routes.voice import voice_bp
    from app.routes.knowledge_bases import knowledge_bp
    from app.routes.knowledge_chat import knowledge_chat_bp
    from app.routes.knowledge_sessions import sessions_bp
    from app.routes.knowledge_stream import knowledge_stream_bp
    from app.routes.knowledge_analytics import analytics_bp
    from app.routes.document_intelligence import intelligence_bp
    from app.routes.knowledge_graph import knowledge_graph_bp
    from app.routes.gemini_routes import gemini_bp
    from app.routes.hybrid_routes import hybrid_bp
    from app.routes.intelligence_routes import (
        intelligence_bp as intelligent_chat_bp
    )
    from app.routes.research_routes import research_bp
    from app.routes.file_intelligence_routes import file_intelligence_bp
    from app.routes.attachment_routes import attachment_bp
    from app.routes.agent_tasks import agent_tasks_bp
    from app.routes.agent_routes import agent_bp
    from app.routes.approvals import approvals_bp
    from app.routes.browser_routes import browser_bp
    from app.routes.debugging_routes import debugging_bp
    from app.routes.repair_routes import repair_bp
    from app.routes.unified_task_routes import unified_bp
    from app.routes.evaluation_routes import evaluation_bp
    app.register_blueprint(uploads_bp)
    app.register_blueprint(documents_bp)
    app.register_blueprint(document_processing_bp)
    app.register_blueprint(document_chat_bp)
    app.register_blueprint(memory_bp)
    app.register_blueprint(settings_bp)
    app.register_blueprint(tool_bp)
    app.register_blueprint(voice_bp)
    app.register_blueprint(knowledge_bp)
    app.register_blueprint(knowledge_chat_bp)
    app.register_blueprint(sessions_bp)
    app.register_blueprint(knowledge_stream_bp)
    app.register_blueprint(analytics_bp)
    app.register_blueprint(intelligence_bp)
    app.register_blueprint(knowledge_graph_bp)
    app.register_blueprint(gemini_bp, url_prefix="/api/ai")
    app.register_blueprint(hybrid_bp, url_prefix="/api/ai")
    app.register_blueprint(intelligent_chat_bp, url_prefix="/api/ai")
    app.register_blueprint(research_bp, url_prefix="/api/ai")
    app.register_blueprint(file_intelligence_bp)
    app.register_blueprint(attachment_bp)
    app.register_blueprint(agent_tasks_bp)
    app.register_blueprint(agent_bp)
    app.register_blueprint(approvals_bp)
    app.register_blueprint(browser_bp)
    app.register_blueprint(debugging_bp)
    app.register_blueprint(repair_bp)
    app.register_blueprint(unified_bp)
    app.register_blueprint(evaluation_bp)

    # Reject revoked JWT tokens.
    @jwt.token_in_blocklist_loader
    def check_if_token_revoked(jwt_header, jwt_payload):
        token = db.session.scalar(
            db.select(TokenBlocklist).filter_by(
                jti=jwt_payload["jti"]
            )
        )

        return token is not None

    # Invalid or expired token response.
    @jwt.unauthorized_loader
    def missing_token(reason):
        return {
            "success": False,
            "message": "Authentication required"
        }, 401

    @jwt.invalid_token_loader
    def invalid_token(reason):
        return {
            "success": False,
            "message": "Invalid authentication token"
        }, 401

    @jwt.expired_token_loader
    def expired_token(jwt_header, jwt_payload):
        return {
            "success": False,
            "message": "Your session has expired. Please log in again."
        }, 401

    @jwt.revoked_token_loader
    def revoked_token(jwt_header, jwt_payload):
        return {
            "success": False,
            "message": "This session has been revoked"
        }, 401

    # Normalize stray whitespace / duplicate slashes before URL matching.
    app.wsgi_app = NormalizePathMiddleware(app.wsgi_app)

    return app
