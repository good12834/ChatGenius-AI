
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
    OLLAMA_CONTEXT_LENGTH = int(
        os.getenv("OLLAMA_CONTEXT_LENGTH", "8192")
    )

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

    # Agent Core: when enabled, requests that have no deterministic
    # tool plan may ask the active model for a validated JSON task plan
    # before falling back to model-driven function calling.
    AGENT_MODEL_PLANNING = (
        os.getenv("AGENT_MODEL_PLANNING", "false").lower() == "true"
    )
    # Autonomous Decision Engine policy flags.
    AGENT_TOOL_AUTONOMY_ENABLED = (
        os.getenv("AGENT_TOOL_AUTONOMY_ENABLED", "true").lower() == "true"
    )
    AGENT_ALLOW_WEB = (
        os.getenv("AGENT_ALLOW_WEB", "true").lower() == "true"
    )
    AGENT_ALLOW_RESEARCH = (
        os.getenv("AGENT_ALLOW_RESEARCH", "true").lower() == "true"
    )
    AGENT_CLARIFICATION_ENABLED = (
        os.getenv("AGENT_CLARIFICATION_ENABLED", "false").lower() == "true"
    )
    AGENT_FALLBACK_AFTER_TOOL_FAILURE = (
        os.getenv("AGENT_FALLBACK_AFTER_TOOL_FAILURE", "false").lower()
        == "true"
    )
    AGENT_MAX_TOOL_STEPS = int(os.getenv("AGENT_MAX_TOOL_STEPS", "5"))
    # Agent Execution Loop: bounded execute -> observe -> reflect -> replan
    # cycles. ``AGENT_MAX_LOOP_TOOL_CALLS`` caps actual tool executions across
    # all iterations; ``AGENT_MAX_REPLANS`` caps follow-up plans; a zero
    # time budget means unlimited.
    AGENT_MAX_LOOP_ITERATIONS = int(
        os.getenv("AGENT_MAX_LOOP_ITERATIONS", "5")
    )
    AGENT_MAX_LOOP_TOOL_CALLS = int(
        os.getenv(
            "AGENT_MAX_LOOP_TOOL_CALLS",
            os.getenv("AGENT_MAX_TOOL_CALLS", "10"),
        )
    )
    AGENT_MAX_REPLANS = int(os.getenv("AGENT_MAX_REPLANS", "2"))
    AGENT_LOOP_STALL_LIMIT = int(os.getenv("AGENT_LOOP_STALL_LIMIT", "2"))
    AGENT_LOOP_TIME_BUDGET_MS = int(
        os.getenv("AGENT_LOOP_TIME_BUDGET_MS", "0")
    )
    AGENT_LOOP_REPLAN_ON_FAILURE = (
        os.getenv("AGENT_LOOP_REPLAN_ON_FAILURE", "true").lower() == "true"
    )
    # Error recovery: one automatic retry for transient tool failures with
    # exponential backoff (unless the plan sets explicit max_retries).
    AGENT_AUTO_RETRY_TRANSIENT = (
        os.getenv("AGENT_AUTO_RETRY_TRANSIENT", "true").lower() == "true"
    )
    AGENT_TOOL_RETRY_BACKOFF_MS = int(
        os.getenv("AGENT_TOOL_RETRY_BACKOFF_MS", "250")
    )
    AGENT_TOOL_RETRY_BACKOFF_MAX_MS = int(
        os.getenv("AGENT_TOOL_RETRY_BACKOFF_MAX_MS", "2000")
    )
    # Agent-level retry backoff (exponential, bounded, cancel-aware).
    AGENT_RETRY_BACKOFF_MS = int(
        os.getenv("AGENT_RETRY_BACKOFF_MS", "250")
    )
    AGENT_RETRY_BACKOFF_MAX_MS = int(
        os.getenv("AGENT_RETRY_BACKOFF_MAX_MS", "1000")
    )
    # Human approval for confirmation-gated tools (write actions). A request
    # times out into a denial; silence never approves.
    AGENT_HUMAN_APPROVAL_ENABLED = (
        os.getenv("AGENT_HUMAN_APPROVAL_ENABLED", "true").lower() == "true"
    )
    AGENT_APPROVAL_TIMEOUT_SECONDS = int(
        os.getenv("AGENT_APPROVAL_TIMEOUT_SECONDS", "120")
    )
    # Observation & Reflection: structured observation summaries and
    # deterministic reflection verdicts.
    AGENT_OBSERVATION_MAX_FACTS = int(
        os.getenv("AGENT_OBSERVATION_MAX_FACTS", "5")
    )
    AGENT_OBSERVATION_SUMMARY_CHARS = int(
        os.getenv("AGENT_OBSERVATION_SUMMARY_CHARS", "500")
    )
    AGENT_REFLECTION_RETRY_TRANSIENT = (
        os.getenv("AGENT_REFLECTION_RETRY_TRANSIENT", "false").lower()
        == "true"
    )
    AGENT_REFLECTION_PARTIAL_VERDICT = os.getenv(
        "AGENT_REFLECTION_PARTIAL_VERDICT", "complete"
    )
    AGENT_REFLECTION_MAX_RECOMMENDATIONS = int(
        os.getenv("AGENT_REFLECTION_MAX_RECOMMENDATIONS", "5")
    )
    AGENT_REFLECTION_COUNT_SKIPPED = (
        os.getenv("AGENT_REFLECTION_COUNT_SKIPPED", "true").lower() == "true"
    )
    # Model-assisted reflection: the deterministic verdict always runs first
    # and is kept whenever the model call fails or returns an unusable answer.
    AGENT_MODEL_REFLECTION_ENABLED = (
        os.getenv("AGENT_MODEL_REFLECTION_ENABLED", "false").lower() == "true"
    )

    # Multi-agent parallelism and budgets.
    AGENT_MAX_CONCURRENT_AGENTS = int(
        os.getenv("AGENT_MAX_CONCURRENT_AGENTS", "3")
    )
    AGENT_AGENT_TIMEOUT_SECONDS = int(
        os.getenv("AGENT_AGENT_TIMEOUT_SECONDS", "120")
    )
    AGENT_TIME_BUDGET_MS = int(os.getenv("AGENT_TIME_BUDGET_MS", "0"))
    AGENT_CORRECTION_ROUNDS = int(
        os.getenv("AGENT_CORRECTION_ROUNDS", "1")
    )
    # Adaptive orchestration: re-plan from findings, bounded per turn.
    AGENT_ADAPTIVE_PLANNING = (
        os.getenv("AGENT_ADAPTIVE_PLANNING", "false").lower() == "true"
    )
    AGENT_MAX_PLAN_ROUNDS = int(
        os.getenv("AGENT_MAX_PLAN_ROUNDS", "3")
    )
    # Advanced agent coordination (Phase 12.5): validated dynamic delegation
    # from agent recommendations and bounded conflict evidence requests.
    AGENT_DYNAMIC_DELEGATION = (
        os.getenv("AGENT_DYNAMIC_DELEGATION", "true").lower() == "true"
    )
    AGENT_MAX_DELEGATIONS = int(
        os.getenv("AGENT_MAX_DELEGATIONS", "3")
    )
    AGENT_EVIDENCE_REQUESTS = int(
        os.getenv("AGENT_EVIDENCE_REQUESTS", "1")
    )
    # Multi-agent run history retention (days). Children cascade on delete.
    AGENT_RUN_RETENTION_DAYS = int(
        os.getenv("AGENT_RUN_RETENTION_DAYS", "30")
    )
    # A run left "running" this long (e.g. server crash) is marked
    # interrupted so it can be resumed.
    AGENT_RUN_STALE_SECONDS = int(
        os.getenv("AGENT_RUN_STALE_SECONDS", "600")
    )
    # Repository root that the coding agent may inspect and patch. Patch
    # paths are confined to it and protected files are never writable.
    AGENT_REPOSITORY_ROOT = os.path.abspath(
        os.getenv("AGENT_REPOSITORY_ROOT") or os.path.dirname(BASE_DIR)
    )
    # Test-only fault injection (e.g. forcing a PDF failure). Never enabled
    # in production.
    ALLOW_FAULT_INJECTION = (
        os.getenv("ALLOW_FAULT_INJECTION", "false").lower() == "true"
    )

    # Coding agent: generate tests and run them in an isolated environment
    # when the request asks for execution.
    CODING_AGENT_RUN_TESTS = (
        os.getenv("CODING_AGENT_RUN_TESTS", "true").lower() == "true"
    )
    CODING_AGENT_TEST_TIMEOUT = int(
        os.getenv("CODING_AGENT_TEST_TIMEOUT", "30")
    )

    # Browser agent: domain restrictions and bounded navigation.
    BROWSER_ALLOWED_DOMAINS = [
        domain.strip()
        for domain in os.getenv("BROWSER_ALLOWED_DOMAINS", "").split(",")
        if domain.strip()
    ]
    BROWSER_BLOCKED_DOMAINS = [
        domain.strip()
        for domain in os.getenv("BROWSER_BLOCKED_DOMAINS", "").split(",")
        if domain.strip()
    ]
    BROWSER_TIMEOUT = int(os.getenv("BROWSER_TIMEOUT", "15"))
    BROWSER_MAX_BYTES = int(
        os.getenv("BROWSER_MAX_BYTES", str(2 * 1024 * 1024))
    )
    # Production isolation gate: when a worker URL is configured, browser
    # sessions run in the isolated worker instead of the API process. The
    # local interactive driver is only a development convenience.
    BROWSER_WORKER_URL = os.getenv("BROWSER_WORKER_URL", "")
    BROWSER_WORKER_TIMEOUT = int(
        os.getenv("BROWSER_WORKER_TIMEOUT", "120")
    )
    BROWSER_ALLOW_LOCAL_DRIVER = (
        os.getenv("BROWSER_ALLOW_LOCAL_DRIVER", "true").lower() == "true"
    )
    # Tool Selection: cap the schemas exposed to the model per request and
    # allow exposing all autonomous tools when nothing matches the request.
    AGENT_MAX_SELECTED_TOOLS = int(os.getenv("AGENT_MAX_SELECTED_TOOLS", "4"))
    AGENT_TOOL_SELECTION_FALLBACK = (
        os.getenv("AGENT_TOOL_SELECTION_FALLBACK", "true").lower() == "true"
    )

    # Multi-Step Tool Chaining: allow later tool steps/calls to reference and
    # consume earlier outputs ({{step_1.result.result}}, {{last...}}).
    AGENT_TOOL_CHAINING_ENABLED = (
        os.getenv("AGENT_TOOL_CHAINING_ENABLED", "true").lower() == "true"
    )

    # Task Persistence & Checkpoint Recovery: persist agent tasks and
    # execution-loop checkpoints in the app database so interrupted tasks can
    # resume from the last completed step.
    AGENT_TASK_PERSISTENCE_ENABLED = (
        os.getenv("AGENT_TASK_PERSISTENCE_ENABLED", "true").lower() == "true"
    )
    AGENT_CHECKPOINT_RECOVERY_ENABLED = (
        os.getenv("AGENT_CHECKPOINT_RECOVERY_ENABLED", "true").lower()
        == "true"
    )
    AGENT_TASK_MAX_CHECKPOINTS = int(
        os.getenv("AGENT_TASK_MAX_CHECKPOINTS", "100")
    )
    AGENT_TASK_STALE_SECONDS = int(
        os.getenv("AGENT_TASK_STALE_SECONDS", "300")
    )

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

    # Phase 12.7.4 provider resilience. Explicit timeout overrides default to
    # 0 ("defer to the legacy provider-specific timeout above").
    PROVIDER_TIMEOUT_GEMINI_MS = int(
        os.getenv("PROVIDER_TIMEOUT_GEMINI_MS", "0") or 0
    )
    PROVIDER_TIMEOUT_GEMINI_RESEARCH_MS = int(
        os.getenv("PROVIDER_TIMEOUT_GEMINI_RESEARCH_MS", "0") or 0
    )
    PROVIDER_TIMEOUT_OLLAMA_SECONDS = int(
        os.getenv("PROVIDER_TIMEOUT_OLLAMA_SECONDS", "0") or 0
    )
    PROVIDER_TIMEOUT_OLLAMA_CONNECT_SECONDS = float(
        os.getenv("PROVIDER_TIMEOUT_OLLAMA_CONNECT_SECONDS", "10")
    )
    PROVIDER_RETRY_ENABLED = (
        os.getenv("PROVIDER_RETRY_ENABLED", "true").lower() == "true"
    )
    PROVIDER_RETRY_MAX_RETRIES = int(
        os.getenv("PROVIDER_RETRY_MAX_RETRIES", "1")
    )
    PROVIDER_RETRY_BASE_DELAY_MS = int(
        os.getenv("PROVIDER_RETRY_BASE_DELAY_MS", "150")
    )
    PROVIDER_RETRY_MAX_DELAY_MS = int(
        os.getenv("PROVIDER_RETRY_MAX_DELAY_MS", "1000")
    )
    PROVIDER_RETRY_JITTER = float(
        os.getenv("PROVIDER_RETRY_JITTER", "0.2")
    )
    PROVIDER_RETRY_AFTER_MAX_SECONDS = float(
        os.getenv("PROVIDER_RETRY_AFTER_MAX_SECONDS", "5")
    )
    PROVIDER_CIRCUIT_FAILURE_THRESHOLD = int(
        os.getenv("PROVIDER_CIRCUIT_FAILURE_THRESHOLD", "3")
    )
    PROVIDER_CIRCUIT_COOLDOWN_SECONDS = float(
        os.getenv("PROVIDER_CIRCUIT_COOLDOWN_SECONDS", "30")
    )

    # Phase 7.10.7 — Advanced File Intelligence & Multimodal AI
    FILE_INTELLIGENCE_ENABLED = (
        os.getenv("FILE_INTELLIGENCE_ENABLED", "true").lower() == "true"
    )
    DOCUMENT_CHUNK_SIZE = int(os.getenv("DOCUMENT_CHUNK_SIZE", "1000"))
    DOCUMENT_CHUNK_OVERLAP = int(os.getenv("DOCUMENT_CHUNK_OVERLAP", "150"))
    DOCUMENT_MAX_CHUNKS = int(os.getenv("DOCUMENT_MAX_CHUNKS", "500"))
    OCR_ENABLED = os.getenv("OCR_ENABLED", "true").lower() == "true"
    TESSERACT_CMD = os.getenv("TESSERACT_CMD") or None
    POPPLER_PATH = os.getenv("POPPLER_PATH") or None
    OLLAMA_BASE_URL = (
        os.getenv("OLLAMA_BASE_URL")
        or os.getenv("OLLAMA_HOST")
        or "http://localhost:11434"
    )
    OLLAMA_EMBEDDING_MODEL = os.getenv(
        "OLLAMA_EMBEDDING_MODEL", "nomic-embed-text"
    )
    OLLAMA_VISION_ENABLED = (
        os.getenv("OLLAMA_VISION_ENABLED", "true").lower() == "true"
    )
    OLLAMA_VISION_MODEL = (
        os.getenv("OLLAMA_VISION_MODEL")
        or os.getenv("OLLAMA_DEFAULT_IMAGE_MODEL")
        or "llava"
    )
    MAX_IMAGE_VISION_BYTES = int(
        os.getenv("MAX_IMAGE_VISION_BYTES", 10 * 1024 * 1024)
    )
