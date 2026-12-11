"""Runtime configuration of the agent service, read from environment variables."""

import os
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Literal, cast, get_args

EmbeddingProviderName = Literal["bedrock", "openai", "xai", "local", "fake"]
LLMProviderName = Literal["bedrock", "openai", "azure_openai", "xai", "fake"]
ThinkingMode = Literal["disabled", "adaptive"]
Effort = Literal["low", "medium", "high"]
LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR"]

# services/agent/src/agent/settings.py -> the repository root is four levels up.
REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PROMPTS_DIR = REPO_ROOT / "prompts"
DEFAULT_FACTS_PATH = REPO_ROOT / "data" / "hotel_facts.yaml"
DEFAULT_PRICING_PATH = REPO_ROOT / "config" / "pricing.yaml"

DEFAULT_EMBEDDING_MODEL_ID = "amazon.titan-embed-text-v2:0"
DEFAULT_MODEL_ID = "eu.anthropic.claude-haiku-5-5"
DEFAULT_XAI_MODEL = "grok-4.7"
DEFAULT_OPENAI_EMBEDDING_MODEL = "text-embedding-3-small"
EU_PROFILE_PREFIX = "eu."
DEFAULT_CHROMA_PATH = Path("chroma")
DEFAULT_COLLECTION = "hotel_corpus"
DEFAULT_CASSETTE_DIR = REPO_ROOT / "eval" / "cassettes"
DEFAULT_AGENT_DB_PATH = Path("agent.db")
DEFAULT_BOOKINGS_BASE_URL = "http://localhost:8001"
DEFAULT_N8N_BASE_URL = "http://localhost:5678"
DEFAULT_AGENT_BASE_URL = "http://localhost:8000"
DEFAULT_TRACES_DIR = Path("traces")


class ConfigurationError(ValueError):
    """An environment variable has an invalid value."""


@dataclass(frozen=True)
class Settings:
    embedding_provider: EmbeddingProviderName = "bedrock"
    aws_region: str | None = None
    bedrock_embedding_model_id: str = DEFAULT_EMBEDDING_MODEL_ID
    embedding_dimension: int = 1024
    chroma_path: Path = field(default=DEFAULT_CHROMA_PATH)
    chroma_collection: str = DEFAULT_COLLECTION
    rag_top_k: int = 5
    rag_min_score: float = 0.35
    # Translate non-Spanish queries into Spanish before searching (D-024): one LLM call more.
    rag_query_translation: bool = False
    llm_provider: LLMProviderName = "bedrock"
    bedrock_model_id: str = DEFAULT_MODEL_ID
    bedrock_thinking: ThinkingMode = "disabled"
    bedrock_effort: Effort = "medium"
    cassette_dir: Path = field(default=DEFAULT_CASSETTE_DIR)
    llm_record: bool = False
    openai_model: str | None = None
    # Sent as reasoning_effort only when set; gpt-6-luna needs "none" to use function tools.
    openai_reasoning_effort: str | None = None
    openai_api_key: str | None = field(default=None, repr=False)
    openai_embedding_model: str = DEFAULT_OPENAI_EMBEDDING_MODEL
    azure_openai_endpoint: str | None = None
    azure_openai_deployment: str | None = None
    azure_openai_api_version: str | None = None
    azure_openai_api_key: str | None = field(default=None, repr=False)
    xai_model: str = DEFAULT_XAI_MODEL
    xai_api_key: str | None = field(default=None, repr=False)
    xai_embedding_model: str | None = None
    """XAI_EMBEDDING_MODEL: no default, xAI does not document its embedding models (D-020)."""
    prompts_dir: Path = field(default=DEFAULT_PROMPTS_DIR)
    prompt_version: str | None = None
    """Overrides prompts/active.yaml when set (PROMPT_VERSION)."""
    facts_path: Path = field(default=DEFAULT_FACTS_PATH)
    agent_db_path: Path = field(default=DEFAULT_AGENT_DB_PATH)
    pricing_path: Path = field(default=DEFAULT_PRICING_PATH)
    debug_trace: bool = False
    bookings_base_url: str = DEFAULT_BOOKINGS_BASE_URL
    bookings_api_key: str | None = field(default=None, repr=False)
    bookings_timeout_s: float = 5.0
    n8n_base_url: str = DEFAULT_N8N_BASE_URL
    handoff_webhook_secret: str | None = field(default=None, repr=False)
    internal_api_key: str | None = field(default=None, repr=False)
    """X-Internal-Key of the /internal endpoints; unset, they answer 503."""
    agent_base_url: str = DEFAULT_AGENT_BASE_URL
    """Base of the ``trace_url`` sent in handoff events."""
    outbox_interval_s: float = 60.0
    fixed_today: date | None = None
    """FIXED_TODAY: the date the agent believes it is (docs/decisions.md D-009)."""
    rate_limit_per_minute: int = 30
    """Requests per minute and client IP (RATE_LIMIT_PER_MINUTE); 0 turns the limit off."""
    cors_origins: tuple[str, ...] = (DEFAULT_AGENT_BASE_URL,)
    """CORS_ORIGINS, comma separated: the only origins a browser may call the API from."""
    retention_days: int = 30
    """RETENTION_DAYS: make purge deletes conversations and handoffs older than this."""
    traces_dir: Path = field(default=DEFAULT_TRACES_DIR)
    """TRACES_DIR: where make traces-export writes <conversation_id>.jsonl."""
    log_level: LogLevel = "INFO"

    def today(self) -> date:
        return self.fixed_today or datetime.now(UTC).date()

    @classmethod
    def from_env(cls) -> "Settings":
        model_id = os.environ.get("BEDROCK_MODEL_ID") or DEFAULT_MODEL_ID
        llm_provider: LLMProviderName = _choice_env("LLM_PROVIDER", LLMProviderName, "bedrock")
        if llm_provider == "bedrock" and not model_id.startswith(EU_PROFILE_PREFIX):
            raise ConfigurationError(
                f"BEDROCK_MODEL_ID must be an EU inference profile starting with "
                f"{EU_PROFILE_PREFIX!r}, not {model_id!r} (docs/open_questions.md Q-010)"
            )
        return cls(
            embedding_provider=_choice_env("EMBEDDING_PROVIDER", EmbeddingProviderName, "bedrock"),
            aws_region=os.environ.get("AWS_REGION") or None,
            bedrock_embedding_model_id=os.environ.get("BEDROCK_EMBEDDING_MODEL_ID")
            or DEFAULT_EMBEDDING_MODEL_ID,
            embedding_dimension=_int_env("EMBEDDING_DIMENSION", 1024),
            chroma_path=Path(os.environ.get("CHROMA_PATH") or DEFAULT_CHROMA_PATH),
            rag_top_k=_int_env("RAG_TOP_K", 5),
            rag_min_score=_float_env("RAG_MIN_SCORE", 0.35),
            rag_query_translation=_bool_env("RAG_QUERY_TRANSLATION", False),
            llm_provider=llm_provider,
            bedrock_model_id=model_id,
            bedrock_thinking=_choice_env("BEDROCK_THINKING", ThinkingMode, "disabled"),
            bedrock_effort=_choice_env("BEDROCK_EFFORT", Effort, "medium"),
            cassette_dir=Path(os.environ.get("LLM_CASSETTE_DIR") or DEFAULT_CASSETTE_DIR),
            llm_record=_bool_env("LLM_RECORD", False),
            openai_model=os.environ.get("OPENAI_MODEL") or None,
            openai_reasoning_effort=os.environ.get("OPENAI_REASONING_EFFORT") or None,
            openai_api_key=os.environ.get("OPENAI_API_KEY") or None,
            openai_embedding_model=os.environ.get("OPENAI_EMBEDDING_MODEL")
            or DEFAULT_OPENAI_EMBEDDING_MODEL,
            azure_openai_endpoint=os.environ.get("AZURE_OPENAI_ENDPOINT") or None,
            azure_openai_deployment=os.environ.get("AZURE_OPENAI_DEPLOYMENT") or None,
            azure_openai_api_version=os.environ.get("AZURE_OPENAI_API_VERSION") or None,
            azure_openai_api_key=os.environ.get("AZURE_OPENAI_API_KEY") or None,
            xai_model=os.environ.get("XAI_MODEL") or DEFAULT_XAI_MODEL,
            xai_api_key=os.environ.get("XAI_API_KEY") or None,
            xai_embedding_model=os.environ.get("XAI_EMBEDDING_MODEL") or None,
            prompts_dir=Path(os.environ.get("PROMPTS_DIR") or DEFAULT_PROMPTS_DIR),
            prompt_version=os.environ.get("PROMPT_VERSION") or None,
            facts_path=Path(os.environ.get("HOTEL_FACTS_PATH") or DEFAULT_FACTS_PATH),
            agent_db_path=Path(os.environ.get("AGENT_DB_PATH") or DEFAULT_AGENT_DB_PATH),
            pricing_path=Path(os.environ.get("PRICING_PATH") or DEFAULT_PRICING_PATH),
            debug_trace=_bool_env("DEBUG_TRACE", False),
            bookings_base_url=os.environ.get("BOOKINGS_BASE_URL") or DEFAULT_BOOKINGS_BASE_URL,
            bookings_api_key=os.environ.get("BOOKINGS_API_KEY") or None,
            bookings_timeout_s=_float_env("BOOKINGS_TIMEOUT_S", 5.0),
            n8n_base_url=os.environ.get("N8N_BASE_URL") or DEFAULT_N8N_BASE_URL,
            handoff_webhook_secret=os.environ.get("HANDOFF_WEBHOOK_SECRET") or None,
            internal_api_key=os.environ.get("INTERNAL_API_KEY") or None,
            agent_base_url=os.environ.get("AGENT_BASE_URL") or DEFAULT_AGENT_BASE_URL,
            outbox_interval_s=_float_env("OUTBOX_INTERVAL_S", 60.0),
            fixed_today=_date_env("FIXED_TODAY"),
            rate_limit_per_minute=_int_env("RATE_LIMIT_PER_MINUTE", 30),
            cors_origins=tuple(
                origin.strip()
                for origin in (os.environ.get("CORS_ORIGINS") or DEFAULT_AGENT_BASE_URL).split(",")
                if origin.strip()
            ),
            retention_days=_int_env("RETENTION_DAYS", 30),
            traces_dir=Path(os.environ.get("TRACES_DIR") or DEFAULT_TRACES_DIR),
            log_level=_choice_env("LOG_LEVEL", LogLevel, "INFO"),
        )


def _choice_env[T](name: str, choices: object, default: T) -> T:
    raw = os.environ.get(name) or default
    allowed = get_args(choices)
    if raw not in allowed:
        raise ConfigurationError(f"{name} must be one of {'|'.join(allowed)}: {raw!r}")
    return cast(T, raw)


def _int_env(name: str, default: int) -> int:
    raw = os.environ.get(name)
    try:
        return int(raw) if raw else default
    except ValueError as error:
        raise ConfigurationError(f"{name} must be an integer: {raw!r}") from error


def _float_env(name: str, default: float) -> float:
    raw = os.environ.get(name)
    try:
        return float(raw) if raw else default
    except ValueError as error:
        raise ConfigurationError(f"{name} must be a number: {raw!r}") from error


def _date_env(name: str) -> date | None:
    raw = os.environ.get(name)
    try:
        return date.fromisoformat(raw) if raw else None
    except ValueError as error:
        raise ConfigurationError(f"{name} must be a date YYYY-MM-DD: {raw!r}") from error


def _bool_env(name: str, default: bool) -> bool:
    raw = (os.environ.get(name) or "").strip().lower()
    if not raw:
        return default
    if raw in {"1", "true", "yes"}:
        return True
    if raw in {"0", "false", "no"}:
        return False
    raise ConfigurationError(f"{name} must be true or false: {raw!r}")
