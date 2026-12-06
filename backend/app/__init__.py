

from flask import Flask
from flask_cors import CORS

from config import Config
from extensions import db, migrate, jwt, limiter
from app.routes.conversations import conversations_bp



def create_app():
    app = Flask(__name__)
    app.register_blueprint(conversations_bp)

    app.config.from_object(Config)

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

    # Register chat routes.
    from app.routes.chat import chat_bp
    app.register_blueprint(chat_bp)

    # Register Phase 7 routes (uploads, documents, memory, voice).
    from app.routes.uploads import uploads_bp
    from app.routes.documents import documents_bp
    from app.routes.memory import memory_bp
    from app.routes.voice import voice_bp
    app.register_blueprint(uploads_bp)
    app.register_blueprint(documents_bp)
    app.register_blueprint(memory_bp)
    app.register_blueprint(voice_bp)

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

    return app
