"""Build providers from settings (LLM_PROVIDER and EMBEDDING_PROVIDER, docs/spec.md 5.1)."""

from agent.providers.azure_openai import AzureOpenAIProvider
from agent.providers.base import LLMProvider
from agent.providers.bedrock import BedrockProvider
from agent.providers.embeddings import (
    BedrockEmbeddingProvider,
    EmbeddingProvider,
    FakeEmbeddingProvider,
    OpenAIEmbeddingProvider,
    XAIEmbeddingProvider,
)
from agent.providers.fake import FakeProvider
from agent.providers.openai_provider import OpenAIProvider
from agent.providers.recording import RecordingProvider
from agent.providers.xai import XAIProvider
from agent.settings import ConfigurationError, Settings

__all__ = [
    "ConfigurationError",
    "embedding_model_id",
    "get_embedding_provider",
    "get_llm_provider",
]


def embedding_model_id(settings: Settings) -> str:
    """The embedding model EMBEDDING_PROVIDER selects, without building a client."""
    if settings.embedding_provider == "fake":
        return FakeEmbeddingProvider.model_id
    if settings.embedding_provider == "openai":
        return settings.openai_embedding_model
    if settings.embedding_provider == "xai":
        return settings.xai_embedding_model or ""
    return settings.bedrock_embedding_model_id


def get_embedding_provider(settings: Settings) -> EmbeddingProvider:
    if settings.embedding_provider == "fake":
        return FakeEmbeddingProvider()
    if settings.embedding_provider == "bedrock":
        return BedrockEmbeddingProvider(
            model_id=settings.bedrock_embedding_model_id,
            dimension=settings.embedding_dimension,
            region=settings.aws_region,
        )
    if settings.embedding_provider == "openai":
        model, api_key = _required(
            settings, "openai_embedding_model", "openai_api_key", variable="EMBEDDING_PROVIDER"
        )
        return OpenAIEmbeddingProvider(model, settings.embedding_dimension, api_key)
    if settings.embedding_provider == "xai":
        model, api_key = _required(
            settings, "xai_embedding_model", "xai_api_key", variable="EMBEDDING_PROVIDER"
        )
        return XAIEmbeddingProvider(model, settings.embedding_dimension, api_key)
    raise ConfigurationError(
        "EMBEDDING_PROVIDER=local is optional in docs/spec.md 5.1 and not implemented "
        "(docs/open_questions.md Q-018); use bedrock, openai, xai or fake"
    )


def get_llm_provider(settings: Settings) -> LLMProvider:
    """The configured LLM provider; with LLM_RECORD=true a live one also records cassettes."""
    if settings.llm_provider == "fake":
        return FakeProvider(settings.cassette_dir)
    provider = _live_llm_provider(settings)
    if settings.llm_record:
        return RecordingProvider(provider, settings.cassette_dir)
    return provider


def _live_llm_provider(settings: Settings) -> LLMProvider:
    if settings.llm_provider == "bedrock":
        return BedrockProvider(
            settings.bedrock_model_id,
            region=settings.aws_region,
            thinking=settings.bedrock_thinking,
            effort=settings.bedrock_effort,
        )
    if settings.llm_provider == "openai":
        model, api_key = _required(settings, "openai_model", "openai_api_key")
        return OpenAIProvider(model, api_key, reasoning_effort=settings.openai_reasoning_effort)
    if settings.llm_provider == "xai":
        model, api_key = _required(settings, "xai_model", "xai_api_key")
        return XAIProvider(model, api_key)
    endpoint, deployment, api_version, api_key = _required(
        settings,
        "azure_openai_endpoint",
        "azure_openai_deployment",
        "azure_openai_api_version",
        "azure_openai_api_key",
    )
    return AzureOpenAIProvider(
        deployment, endpoint=endpoint, api_key=api_key, api_version=api_version
    )


def _required(settings: Settings, *names: str, variable: str = "LLM_PROVIDER") -> list[str]:
    """The values of the named settings, or a ConfigurationError naming the missing ones."""
    values = {name: getattr(settings, name) for name in names}
    missing = [name.upper() for name, value in values.items() if not value]
    if missing:
        selected = getattr(settings, variable.lower())
        raise ConfigurationError(
            f"{variable}={selected} needs {', '.join(missing)} (see .env.example)"
        )
    return [str(value) for value in values.values()]
