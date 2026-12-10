"""Runtime configuration of the agent service, read from environment variables."""

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, cast, get_args

EmbeddingProviderName = Literal["bedrock", "local", "fake"]

DEFAULT_EMBEDDING_MODEL_ID = "amazon.titan-embed-text-v2:0"
DEFAULT_CHROMA_PATH = Path("chroma")
DEFAULT_COLLECTION = "hotel_corpus"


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

    @classmethod
    def from_env(cls) -> "Settings":
        provider = os.environ.get("EMBEDDING_PROVIDER") or "bedrock"
        if provider not in get_args(EmbeddingProviderName):
            raise ConfigurationError(
                f"EMBEDDING_PROVIDER must be one of bedrock|local|fake: {provider!r}"
            )
        return cls(
            embedding_provider=cast(EmbeddingProviderName, provider),
            aws_region=os.environ.get("AWS_REGION") or None,
            bedrock_embedding_model_id=os.environ.get("BEDROCK_EMBEDDING_MODEL_ID")
            or DEFAULT_EMBEDDING_MODEL_ID,
            embedding_dimension=_int_env("EMBEDDING_DIMENSION", 1024),
            chroma_path=Path(os.environ.get("CHROMA_PATH") or DEFAULT_CHROMA_PATH),
            rag_top_k=_int_env("RAG_TOP_K", 5),
            rag_min_score=_float_env("RAG_MIN_SCORE", 0.35),
        )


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
