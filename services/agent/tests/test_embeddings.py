"""Tests for milestone 2 (T2.2): embedding providers and factory."""

import io
import json
import math
from typing import TYPE_CHECKING

import boto3
import pytest
from botocore.response import StreamingBody
from botocore.stub import Stubber

from agent.providers.embeddings import (
    BedrockEmbeddingProvider,
    EmbeddingError,
    EmbeddingProvider,
    FakeEmbeddingProvider,
)
from agent.providers.factory import ConfigurationError, get_embedding_provider
from agent.settings import Settings

if TYPE_CHECKING:
    from mypy_boto3_bedrock_runtime import BedrockRuntimeClient

MODEL_ID = "amazon.titan-embed-text-v2:0"
DIM = 256
VECTOR_A = [0.01 * (i % 7) for i in range(DIM)]
VECTOR_B = [0.02 * (i % 5) for i in range(DIM)]


def _cosine(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b, strict=True))


# Fake provider ------------------------------------------------------------------------------


def test_fake_provider_satisfies_the_protocol() -> None:
    provider: EmbeddingProvider = FakeEmbeddingProvider()
    assert provider.name == "fake"
    assert provider.dimension == 384


def test_fake_embeddings_are_deterministic_and_unit_length() -> None:
    provider = FakeEmbeddingProvider(dimension=64)
    first = provider.embed(["¿A qué hora es el check-in?"], input_type="query")
    second = FakeEmbeddingProvider(dimension=64).embed(
        ["¿A qué hora es el check-in?"], input_type="document"
    )
    assert first == second
    assert len(first[0]) == 64
    assert math.isclose(math.sqrt(sum(x * x for x in first[0])), 1.0, rel_tol=1e-9)


def test_fake_embeddings_rank_lexical_overlap_higher() -> None:
    provider = FakeEmbeddingProvider()
    query, related, unrelated = provider.embed(
        [
            "¿Cuánto cuesta el aparcamiento?",
            "El aparcamiento del garaje cuesta 18 € por 24 horas.",
            "El spa abre de 10:00 a 21:00.",
        ],
        input_type="document",
    )
    assert _cosine(query, related) > _cosine(query, unrelated)


def test_fake_embeddings_ignore_accents_and_case() -> None:
    provider = FakeEmbeddingProvider()
    a, b = provider.embed(["Cancelación GRATUITA", "cancelacion gratuita"], input_type="query")
    assert math.isclose(_cosine(a, b), 1.0, rel_tol=1e-9)


def test_fake_embedding_of_empty_text_is_still_a_unit_vector() -> None:
    (vector,) = FakeEmbeddingProvider(dimension=8).embed(["  ¿?  "], input_type="query")
    assert math.isclose(sum(x * x for x in vector), 1.0)


def test_fake_provider_rejects_a_tiny_dimension() -> None:
    with pytest.raises(ValueError, match="dimension"):
        FakeEmbeddingProvider(dimension=1)


# Bedrock provider with a stubbed client (no network) ----------------------------------------


@pytest.fixture
def bedrock_client(monkeypatch: pytest.MonkeyPatch) -> "BedrockRuntimeClient":
    monkeypatch.delenv("AWS_PROFILE", raising=False)
    return boto3.client(
        "bedrock-runtime",
        region_name="eu-west-1",
        aws_access_key_id="testing",
        aws_secret_access_key="testing",
    )


def _titan_response(vector: list[float]) -> dict[str, object]:
    raw = json.dumps({"embedding": vector, "inputTextTokenCount": 5}).encode()
    return {"body": StreamingBody(io.BytesIO(raw), len(raw)), "contentType": "application/json"}


def test_bedrock_provider_calls_titan_v2_once_per_text(
    bedrock_client: "BedrockRuntimeClient",
) -> None:
    provider = BedrockEmbeddingProvider(model_id=MODEL_ID, dimension=DIM, client=bedrock_client)
    with Stubber(bedrock_client) as stub:
        for text, vector in [("hola", VECTOR_A), ("adeus", VECTOR_B)]:
            stub.add_response(
                "invoke_model",
                _titan_response(vector),
                {
                    "modelId": MODEL_ID,
                    "contentType": "application/json",
                    "accept": "application/json",
                    "body": json.dumps({"inputText": text, "dimensions": DIM, "normalize": True}),
                },
            )
        vectors = provider.embed(["hola", "adeus"], input_type="document")
        stub.assert_no_pending_responses()
    assert vectors == [VECTOR_A, VECTOR_B]
    assert provider.name == "bedrock"
    assert provider.model_id == MODEL_ID


def test_bedrock_provider_rejects_a_vector_of_the_wrong_dimension(
    bedrock_client: "BedrockRuntimeClient",
) -> None:
    provider = BedrockEmbeddingProvider(model_id=MODEL_ID, dimension=DIM, client=bedrock_client)
    with Stubber(bedrock_client) as stub:
        stub.add_response("invoke_model", _titan_response([0.1, 0.2, 0.3]))
        with pytest.raises(EmbeddingError, match="dimension"):
            provider.embed(["hola"], input_type="query")


def test_bedrock_provider_wraps_client_errors(bedrock_client: "BedrockRuntimeClient") -> None:
    provider = BedrockEmbeddingProvider(model_id=MODEL_ID, dimension=DIM, client=bedrock_client)
    with Stubber(bedrock_client) as stub:
        stub.add_client_error("invoke_model", service_error_code="AccessDeniedException")
        with pytest.raises(EmbeddingError, match="AccessDeniedException"):
            provider.embed(["hola"], input_type="query")


def test_bedrock_provider_only_accepts_titan_v2_dimensions() -> None:
    with pytest.raises(ValueError, match="dimension"):
        BedrockEmbeddingProvider(model_id=MODEL_ID, dimension=300, client=object())


# Factory ------------------------------------------------------------------------------------


def test_factory_builds_the_fake_provider() -> None:
    provider = get_embedding_provider(Settings(embedding_provider="fake"))
    assert isinstance(provider, FakeEmbeddingProvider)


def test_factory_builds_the_bedrock_provider_without_calling_aws(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("AWS_PROFILE", raising=False)
    settings = Settings(
        embedding_provider="bedrock", aws_region="eu-west-1", embedding_dimension=512
    )
    provider = get_embedding_provider(settings)
    assert isinstance(provider, BedrockEmbeddingProvider)
    assert provider.dimension == 512


def test_factory_rejects_the_unimplemented_local_provider() -> None:
    with pytest.raises(ConfigurationError, match="local"):
        get_embedding_provider(Settings(embedding_provider="local"))


def test_settings_read_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("EMBEDDING_PROVIDER", "fake")
    monkeypatch.setenv("CHROMA_PATH", "/tmp/chroma-test")
    monkeypatch.setenv("RAG_TOP_K", "7")
    monkeypatch.setenv("RAG_MIN_SCORE", "0.5")
    settings = Settings.from_env()
    assert settings.embedding_provider == "fake"
    assert settings.chroma_path.as_posix().endswith("chroma-test")
    assert settings.rag_top_k == 7
    assert settings.rag_min_score == 0.5


def test_settings_reject_an_unknown_provider(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("EMBEDDING_PROVIDER", "nope")
    with pytest.raises(ConfigurationError, match="EMBEDDING_PROVIDER"):
        Settings.from_env()


# Live (run by hand with `uv run pytest -m live`; never in CI) -------------------------------


@pytest.mark.live
def test_live_bedrock_titan_embeds_multilingual_text() -> None:
    settings = Settings.from_env()
    provider = BedrockEmbeddingProvider(
        model_id=settings.bedrock_embedding_model_id,
        dimension=settings.embedding_dimension,
        region=settings.aws_region,
    )
    es, gl, unrelated = provider.embed(
        [
            "¿Admiten perros en el hotel?",
            "Admiten cans no hotel?",
            "El restaurante cierra los domingos por la noche.",
        ],
        input_type="query",
    )
    assert len(es) == settings.embedding_dimension
    assert _cosine(es, gl) > _cosine(es, unrelated)
