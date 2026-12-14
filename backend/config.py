
import os
from datetime import timedelta
from urllib.parse import quote_plus

from dotenv import load_dotenv

load_dotenv()

password = quote_plus(os.getenv("DB_PASSWORD", ""))

BASE_DIR = os.path.abspath(os.path.dirname(__file__))


class Config:
    SECRET_KEY = os.getenv("SECRET_KEY")

    # Private upload storage. Never place this inside a public web root.
    UPLOAD_FOLDER = os.path.abspath(
        os.getenv("UPLOAD_FOLDER") or os.path.join(BASE_DIR, "private_uploads")
    )
    MAX_CONTENT_LENGTH = int(os.getenv("MAX_UPLOAD_BYTES", 10 * 1024 * 1024))
    ALLOWED_UPLOAD_EXTENSIONS = {".pdf", ".docx", ".txt", ".csv"}

    # Private PDF report storage. Never serve this folder statically.
    REPORT_FOLDER = os.path.abspath(
        os.getenv("REPORT_FOLDER") or os.path.join(BASE_DIR, "private_reports")
    )
    SQLALCHEMY_DATABASE_URI = (
        f"mysql+pymysql://"
        f"{os.getenv('DB_USER', 'root')}:"
        f"{password}@"
        f"{os.getenv('DB_HOST', 'localhost')}:"
        f"{os.getenv('DB_PORT', '3306')}/"
        f"{os.getenv('DB_NAME', 'chatgenius_ai')}"
    )

    SQLALCHEMY_TRACK_MODIFICATIONS = False

    JWT_SECRET_KEY = os.getenv("JWT_SECRET_KEY")

    JWT_ACCESS_TOKEN_EXPIRES = timedelta(hours=1)

    JWT_TOKEN_LOCATION = ["headers"]

    JWT_HEADER_NAME = "Authorization"

    JWT_HEADER_TYPE = "Bearer"

    # Ollama (used by document intelligence and chat services).
    OLLAMA_HOST = (
        os.getenv("OLLAMA_HOST")
        or os.getenv("OLLAMA_BASE_URL")
        or "http://localhost:11434"
    )
    OLLAMA_DEFAULT_CHAT_MODEL = os.getenv(
        "OLLAMA_DEFAULT_CHAT_MODEL", "llama3.2"
    )
    OLLAMA_DEFAULT_CODE_MODEL = os.getenv(
        "OLLAMA_DEFAULT_CODE_MODEL", OLLAMA_DEFAULT_CHAT_MODEL
    )
    OLLAMA_DEFAULT_IMAGE_MODEL = os.getenv(
        "OLLAMA_DEFAULT_IMAGE_MODEL", "llava:7b"
    )
    # Single local model used by chat/RAG services. Falls back to the
    # per-task chat model when only OLLAMA_DEFAULT_CHAT_MODEL is set.
    OLLAMA_DEFAULT_MODEL = (
        os.getenv("OLLAMA_DEFAULT_MODEL") or OLLAMA_DEFAULT_CHAT_MODEL
    )
    OLLAMA_TIMEOUT = int(os.getenv("OLLAMA_TIMEOUT", "120"))

    # Local Cross-Encoder reranking (Phase 7.8.9). The model is downloaded
    # on first use and cached locally afterwards.
    RERANKER_ENABLED = (
        os.getenv("RERANKER_ENABLED", "true").lower() == "true"
    )
    RERANKER_MODEL = os.getenv(
        "RERANKER_MODEL",
        "cross-encoder/ms-marco-MiniLM-L-6-v2"
    )
    RERANKER_DEVICE = os.getenv("RERANKER_DEVICE", "cpu")
    RERANKER_BATCH_SIZE = int(os.getenv("RERANKER_BATCH_SIZE", "16"))
    RERANKER_CANDIDATE_LIMIT = int(
        os.getenv("RERANKER_CANDIDATE_LIMIT", "20")
    )
    RERANKER_TOP_K = int(os.getenv("RERANKER_TOP_K", "8"))

    # Gemini (online AI provider). Disabled unless explicitly enabled and
    # an API key is configured.
    GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
    GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.8-flash")
    GEMINI_ENABLED = (
        os.getenv("GEMINI_ENABLED", "false").lower() == "true"
    )
    GEMINI_TIMEOUT_MS = int(os.getenv("GEMINI_TIMEOUT_MS", "120000"))
    # Failover chain for free-tier quotas, which are metered per model.
    GEMINI_FALLBACK_MODELS = [
        model.strip()
        for model in os.getenv("GEMINI_FALLBACK_MODELS", "").split(",")
        if model.strip()
    ]
    # Identical prompts are cached in-process to save quota (0 disables).
    GEMINI_CACHE_TTL_MS = int(os.getenv("GEMINI_CACHE_TTL_MS", "0"))

    # Google's Enterprise/Interactions endpoint requires the Agent Platform
    # API on the Cloud project. Off by default so API-key calls keep working.
    GEMINI_ENTERPRISE_MODE = (
        os.getenv("GEMINI_ENTERPRISE_MODE", "false").lower() == "true"
    )

    # Deep research makes one grounded request, so it gets a longer timeout.
    GEMINI_RESEARCH_TIMEOUT_MS = int(
        os.getenv("GEMINI_RESEARCH_TIMEOUT_MS", "60000")
    )

    # No-key live weather data used only when Google grounding is
    # unavailable. Open-Meteo requires no API key.
    WEATHER_FALLBACK_ENABLED = (
        os.getenv("WEATHER_FALLBACK_ENABLED", "false").lower() == "true"
    )
    WEATHER_FALLBACK_TIMEOUT = int(
        os.getenv("WEATHER_FALLBACK_TIMEOUT", "10")
    )

    # Keyless news headlines used only when Google grounding is unavailable.
    NEWS_FALLBACK_ENABLED = (
        os.getenv("NEWS_FALLBACK_ENABLED", "false").lower() == "true"
    )
    NEWS_FALLBACK_TIMEOUT = int(
        os.getenv("NEWS_FALLBACK_TIMEOUT", "12")
    )

    # Hybrid AI router (Gemini + Ollama).
    OLLAMA_ENABLED = (
        os.getenv("OLLAMA_ENABLED", "true").lower() == "true"
    )
    AI_DEFAULT_PROVIDER = (
        os.getenv("AI_DEFAULT_PROVIDER")
        or os.getenv("DEFAULT_AI_PROVIDER")
        or "auto"
    )
    AI_FALLBACK_ENABLED = (
        os.getenv("AI_FALLBACK_ENABLED", "true").lower() == "true"
    )
    AI_REQUEST_TIMEOUT = int(os.getenv("AI_REQUEST_TIMEOUT", "240"))
