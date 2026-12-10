"""Build providers from settings (LLM_PROVIDER and EMBEDDING_PROVIDER, docs/spec.md 5.1)."""

from agent.providers.azure_openai import AzureOpenAIProvider
from agent.providers.base import LLMProvider
from agent.providers.bedrock import BedrockProvider
from agent.providers.embeddings import (
    BedrockEmbeddingProvider,
    EmbeddingProvider,
    FakeEmbeddingProvider,
)
from agent.providers.fake import FakeProvider
from agent.providers.openai_provider import OpenAIProvider
from agent.providers.recording import RecordingProvider
from agent.settings import ConfigurationError, Settings

__all__ = ["ConfigurationError", "get_embedding_provider", "get_llm_provider"]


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
        return OpenAIProvider(model, api_key)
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


def _required(settings: Settings, *names: str) -> list[str]:
    """The values of the named settings, or a ConfigurationError naming the missing ones."""
    values = {name: getattr(settings, name) for name in names}
    missing = [name.upper() for name, value in values.items() if not value]
    if missing:
        raise ConfigurationError(
            f"LLM_PROVIDER={settings.llm_provider} needs {', '.join(missing)} (see .env.example)"
        )
    return [str(value) for value in values.values()]
