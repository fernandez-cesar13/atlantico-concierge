"""Build providers from settings (EMBEDDING_PROVIDER=bedrock|local|fake)."""

from agent.providers.embeddings import (
    BedrockEmbeddingProvider,
    EmbeddingProvider,
    FakeEmbeddingProvider,
)
from agent.settings import ConfigurationError, Settings

__all__ = ["ConfigurationError", "get_embedding_provider"]


def get_embedding_provider(settings: Settings) -> EmbeddingProvider:
    if settings.embedding_provider == "fake":
        return FakeEmbeddingProvider()
    if settings.embedding_provider == "bedrock":
        return BedrockEmbeddingProvider(
            model_id=settings.bedrock_embedding_model_id,
            dimension=settings.embedding_dimension,
            region=settings.aws_region,
        )
    raise ConfigurationError(
        "EMBEDDING_PROVIDER=local is optional in docs/spec.md 5.1 and not implemented "
        "(docs/open_questions.md Q-018); use bedrock or fake"
    )
