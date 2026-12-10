"""Runtime configuration of the agent service, read from environment variables."""

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, cast, get_args

EmbeddingProviderName = Literal["bedrock", "local", "fake"]
LLMProviderName = Literal["bedrock", "openai", "azure_openai", "fake"]
ThinkingMode = Literal["disabled", "adaptive"]
Effort = Literal["low", "medium", "high"]

DEFAULT_EMBEDDING_MODEL_ID = "amazon.titan-embed-text-v2:0"
DEFAULT_MODEL_ID = "eu.anthropic.claude-haiku-5-5"
EU_PROFILE_PREFIX = "eu."
DEFAULT_CHROMA_PATH = Path("chroma")
DEFAULT_COLLECTION = "hotel_corpus"
DEFAULT_CASSETTE_DIR = Path("eval/cassettes")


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
    llm_provider: LLMProviderName = "bedrock"
    bedrock_model_id: str = DEFAULT_MODEL_ID
    bedrock_thinking: ThinkingMode = "disabled"
    bedrock_effort: Effort = "medium"
    cassette_dir: Path = field(default=DEFAULT_CASSETTE_DIR)
    llm_record: bool = False
    openai_model: str | None = None
    openai_api_key: str | None = field(default=None, repr=False)
    azure_openai_endpoint: str | None = None
    azure_openai_deployment: str | None = None
    azure_openai_api_version: str | None = None
    azure_openai_api_key: str | None = field(default=None, repr=False)

    @classmethod
    def from_env(cls) -> "Settings":
        model_id = os.environ.get("BEDROCK_MODEL_ID") or DEFAULT_MODEL_ID
        if not model_id.startswith(EU_PROFILE_PREFIX):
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
            llm_provider=_choice_env("LLM_PROVIDER", LLMProviderName, "bedrock"),
            bedrock_model_id=model_id,
            bedrock_thinking=_choice_env("BEDROCK_THINKING", ThinkingMode, "disabled"),
            bedrock_effort=_choice_env("BEDROCK_EFFORT", Effort, "medium"),
            cassette_dir=Path(os.environ.get("LLM_CASSETTE_DIR") or DEFAULT_CASSETTE_DIR),
            llm_record=_bool_env("LLM_RECORD", False),
            openai_model=os.environ.get("OPENAI_MODEL") or None,
            openai_api_key=os.environ.get("OPENAI_API_KEY") or None,
            azure_openai_endpoint=os.environ.get("AZURE_OPENAI_ENDPOINT") or None,
            azure_openai_deployment=os.environ.get("AZURE_OPENAI_DEPLOYMENT") or None,
            azure_openai_api_version=os.environ.get("AZURE_OPENAI_API_VERSION") or None,
            azure_openai_api_key=os.environ.get("AZURE_OPENAI_API_KEY") or None,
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


def _bool_env(name: str, default: bool) -> bool:
    raw = (os.environ.get(name) or "").strip().lower()
    if not raw:
        return default
    if raw in {"1", "true", "yes"}:
        return True
    if raw in {"0", "false", "no"}:
        return False
    raise ConfigurationError(f"{name} must be true or false: {raw!r}")
