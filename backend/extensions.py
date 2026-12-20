import os
from pathlib import Path

from flask import request
from flask_sqlalchemy import SQLAlchemy
from flask_migrate import Migrate
from flask_jwt_extended import JWTManager
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address

# Importing registers the ``sqlalchemy://`` scheme with limits/Flask-Limiter.
from rate_limit_storage import SQLAlchemyStorage  # noqa: F401

db = SQLAlchemy()

migrate = Migrate()

jwt = JWTManager()

# Directory within which file-read tool operations are confined. Resolved at
# import time so tools can reference it without pulling in the full config.
ALLOWED_UPLOAD_DIR = str(
    Path(
        os.getenv("UPLOAD_FOLDER")
        or os.path.join(
            os.path.abspath(os.path.dirname(__file__)), "private_uploads"
        )
    ).resolve()
)


def _is_preflight_request():
    """CORS preflight checks should never consume the rate-limit quota."""
    return request.method == "OPTIONS"


def _resolve_rate_limit_storage():
    """Pick the rate-limit backend from ``RATE_LIMIT_STORAGE_URL``.

    With no URL configured, counters live in the application database via the
    SQLAlchemy backend (shared across workers and persistent across restarts).
    Redis/Memcached/Mongo URLs are passed through to Flask-Limiter/limits.
    A database URL is routed to the SQLAlchemy backend directly.
    """
    raw = (os.getenv("RATE_LIMIT_STORAGE_URL") or "").strip()
    if not raw:
        return "sqlalchemy://", {}
    database_prefixes = (
        "mysql://",
        "mysql+pymysql://",
        "mariadb://",
        "mariadb+pymysql://",
        "postgresql://",
        "postgresql+psycopg2://",
        "postgres://",
        "sqlite://",
    )
    if raw.startswith(database_prefixes):
        return "sqlalchemy://", {"database_uri": raw}
    return raw, {}


_RATE_LIMIT_STORAGE_URI, _RATE_LIMIT_STORAGE_OPTIONS = (
    _resolve_rate_limit_storage()
)

# A chat UI makes several API calls per page load, so the old 50/hour global
# limit was exhausted during normal use and surfaced as errors on every
# request. Keep generous global limits, ignore OPTIONS preflights, and let
# individual routes (auth) enforce tighter limits.
limiter = Limiter(
    key_func=get_remote_address,
    default_limits=[
        os.getenv("RATE_LIMIT_DAILY", "10000 per day"),
        os.getenv("RATE_LIMIT_HOURLY", "1000 per hour"),
    ],
    default_limits_exempt_when=_is_preflight_request,
    storage_uri=_RATE_LIMIT_STORAGE_URI,
    storage_options=_RATE_LIMIT_STORAGE_OPTIONS or None,
)
