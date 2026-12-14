import os

from flask import request
from flask_sqlalchemy import SQLAlchemy
from flask_migrate import Migrate
from flask_jwt_extended import JWTManager
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address

db = SQLAlchemy()

migrate = Migrate()

jwt = JWTManager()


def _is_preflight_request():
    """CORS preflight checks should never consume the rate-limit quota."""
    return request.method == "OPTIONS"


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
)
