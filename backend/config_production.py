"""Production configuration for ChatGenius-AI.

Validated against Phase 10.2 Docker isolation requirements and
Phase 12.7.5 multi-agent workflow acceptance tests.

Do NOT commit real secrets to version control. Use a secret manager
or environment variable injection in production.
"""

import os
from datetime import timedelta
from urllib.parse import quote_plus

from dotenv import load_dotenv

# Load .env.production first, then allow .env overrides for local dev
load_dotenv(".env.production", override=False)
load_dotenv()  # override with .env for local development

password = quote_plus(os.getenv("DB_PASSWORD", ""))

BASE_DIR = os.path.abspath(os.path.dirname(__file__))


class ProductionConfig:
    """Production configuration - validated for deployment."""

    # === Security ===
    SECRET_KEY = os.getenv("SECRET_KEY")
    JWT_SECRET_KEY = os.getenv("JWT_SECRET_KEY")

    # Ensure secrets are configured for production
    if not SECRET_KEY or SECRET_KEY == "REPLACE_WITH_PRODUCTION_SECRET_KEY":
        raise ValueError("SECRET_KEY must be set in production environment")
    if not JWT_SECRET_KEY or JWT_SECRET_KEY == "REPLACE_WITH_PRODUCTION_JWT_SECRET":
        raise ValueError("JWT_SECRET_KEY must be set in production environment")

    # === Upload Security ===
    # Never place upload folders inside a public web root
    UPLOAD_FOLDER = os.path.abspath(
        os.getenv("UPLOAD_FOLDER")
        or os.getenv("PRIVATE_UPLOAD_FOLDER")
        or os.path.join(BASE_DIR, "private_uploads")
    )
    MAX_CONTENT_LENGTH = int(
        os.getenv(
            "MAX_UPLOAD_BYTES",
            int(os.getenv("MAX_UPLOAD_SIZE_MB", "10")) * 1024 * 1024,
        )
    )
    ALLOWED_UPLOAD_EXTENSIONS = {
        ".pdf",
        ".docx",
        ".txt",
        ".csv",
        ".json",
        ".xlsx",
        ".png",
        ".jpg",
        ".jpeg",
        ".webp",
    }

    # === Report Storage ===
    REPORT_FOLDER = os.path.abspath(
        os.getenv("REPORT_FOLDER") or os.path.join(BASE_DIR, "private_reports")
    )

    # === Database ===
    SQLALCHEMY_DATABASE_URI = (
        f"mysql+pymysql://"
        f"{os.getenv('DB_USER', 'root')}:"  # override in production
        f"{password}@"
        f"{os.getenv('DB_HOST', 'localhost')}:"  # override in production
        f"{os.getenv('DB_PORT', '3306')}/"  # override in production
        f"{os.getenv('DB_NAME', 'chatgenius_ai_prod')}"  # override in production
    )
    SQLALCHEMY_TRACK_MODIFICATIONS = False

    # === JWT Configuration ===
    JWT_SECRET_KEY = os.getenv("JWT_SECRET_KEY")
    JWT_ACCESS_TOKEN_EXPIRES = timedelta(hours=1)
    JWT_TOKEN_LOCATION = ["headers"]
    JWT_HEADER_NAME = "Authorization"
    JWT_HEADER_TYPE = "Bearer"

    # === Ollama (local / document intelligence) ===
    OLLAMA_HOST = (
        os.getenv("OLLAMA_HOST")
        or os.getenv("OLLAMA_BASE_URL")
        or "http://host.docker.internal:11434"
    )
    OLLAMA_DEFAULT_CHAT_MODEL = os.getenv(
        "OLLAMA_DEFAULT_CHAT_MODEL", "llama3.2"
    )
    OLLAMA_DEFAULT_CODE_MODEL = os.getenv(
        "OLLAMA_DEFAULT_CODE_MODEL", "llama3.2"
    )
    OLLAMA_DEFAULT_IMAGE_MODEL = os.getenv(
        "OLLAMA_DEFAULT_IMAGE_MODEL", "llava:7b"
    )
    OLLAMA_TIMEOUT = int(os.getenv("OLLAMA_TIMEOUT", "300"))
    OLLAMA_CONTEXT_LENGTH = int(os.getenv("OLLAMA_CONTEXT_LENGTH", "2048"))
    OLLAMA_EMBEDDING_MODEL = os.getenv("OLLAMA_EMBEDDING_MODEL", "nomic-embed-text")
    OLLAMA_EMBEDDING_TIMEOUT = int(os.getenv("OLLAMA_EMBEDDING_TIMEOUT", "120"))
    EMBEDDING_BATCH_SIZE = int(os.getenv("EMBEDDING_BATCH_SIZE", "16"))
    AI_REQUEST_TIMEOUT = int(os.getenv("AI_REQUEST_TIMEOUT", "300"))

    # === AI Provider Configuration ===
    DEFAULT_AI_PROVIDER = os.getenv("DEFAULT_AI_PROVIDER", "ollama")

    # Gemini (cloud) - only enable when GEMINI_API_KEY is valid
    GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
    GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-1.5-flash")
    GEMINI_ENABLED = os.getenv("GEMINI_ENABLED", "false").lower() == "true"
    GEMINI_TIMEOUT_MS = int(os.getenv("GEMINI_TIMEOUT_MS", "15000"))
    GEMINI_FALLBACK_MODELS = os.getenv(
        "GEMINI_FALLBACK_MODELS", "gemini-1.5-flash,gemini-1.5-flash-8b"
    ).split(",")
    GEMINI_CACHE_TTL_MS = int(os.getenv("GEMINI_CACHE_TTL_MS", "300000"))
    GEMINI_ENTERPRISE_MODE = os.getenv("GEMINI_ENTERPRISE_MODE", "false").lower() == "true"
    GEMINI_RESEARCH_TIMEOUT_MS = int(os.getenv("GEMINI_RESEARCH_TIMEOUT_MS", "60000"))

    AI_MODEL = os.getenv("AI_MODEL", "gemini-1.5-flash")

    # ---- Stability AI (text-to-image) ----
    STABILITY_API_KEY = os.getenv("STABILITY_API_KEY")
    STABILITY_IMAGE_ENDPOINT = os.getenv(
        "STABILITY_IMAGE_ENDPOINT", "https://api.stability.ai/v2beta/stable-image/generate/core"
    )

    # ---- Hybrid AI router ----
    OLLAMA_ENABLED = os.getenv("OLLAMA_ENABLED", "true").lower() == "true"
    AI_FALLBACK_ENABLED = os.getenv("AI_FALLBACK_ENABLED", "true").lower() == "true"

    # ---- Production Rate Limits ----
    RATE_LIMIT_DAILY = os.getenv("RATE_LIMIT_DAILY", "10000 per day")
    RATE_LIMIT_HOURLY = os.getenv("RATE_LIMIT_HOURLY", "1000 per hour")

    # ---- Production Security Context ----
    PRODUCTION_USER = os.getenv("PRODUCTION_USER", "nonroot")
    CPU_LIMIT = os.getenv("CPU_LIMIT", "100m")
    MEMORY_LIMIT = os.getenv("MEMORY_LIMIT", "128Mi")
    STORAGE_LIMIT = os.getenv("STORAGE_LIMIT", "50Mi")

    # === Development / Feature Flags ===
    # These are intentionally overridable per-environment
    DEBUG = os.getenv("FLASK_DEBUG", "false").lower() == "true"
    TESTING = os.getenv("TESTING", "false").lower() == "true"


# Export the configured instance for convenience
config = ProductionConfig()