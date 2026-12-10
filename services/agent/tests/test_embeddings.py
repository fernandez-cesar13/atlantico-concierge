"""Tests for milestone 2 (T2.2): embedding providers and factory."""

import io
import json
import math
from typing import TYPE_CHECKING, Any

import boto3
import httpx2
import openai
import pytest
from botocore.response import StreamingBody
from botocore.stub import Stubber

from agent.providers.embeddings import (
    BedrockEmbeddingProvider,
    EmbeddingError,
    EmbeddingProvider,
    FakeEmbeddingProvider,
    OpenAIEmbeddingProvider,
    XAIEmbeddingProvider,
)
from agent.providers.factory import (
    ConfigurationError,
    embedding_model_id,
    get_embedding_provider,
)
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


# xAI provider (OpenAI client over a simulated HTTP backend) ----------------------------------


def _xai_client(handler: Any, base_url: str = "https://api.x.ai/v1") -> openai.OpenAI:
    return openai.OpenAI(
        api_key="test-key",
        base_url=base_url,
        max_retries=0,
        http_client=openai.DefaultHttpx2Client(transport=httpx2.MockTransport(handler)),
    )


def _embedding_reply(vectors: list[list[float]]) -> dict[str, Any]:
    # Returned out of order on purpose: the provider must sort by index.
    data = [
        {"object": "embedding", "index": index, "embedding": vector}
        for index, vector in reversed(list(enumerate(vectors)))
    ]
    return {
        "object": "list",
        "data": data,
        "model": "grok-embed-test",
        "usage": {"prompt_tokens": 4, "total_tokens": 4},
    }


def test_xai_provider_embeds_a_batch_in_one_call_without_prefixes() -> None:
    sent: list[dict[str, Any]] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        sent.append({"url": str(request.url), "body": json.loads(request.content)})
        return httpx2.Response(200, json=_embedding_reply([VECTOR_A, VECTOR_B]))

    provider = XAIEmbeddingProvider("grok-embed-test", dimension=DIM, client=_xai_client(handler))

    vectors = provider.embed(["¿Tenéis parking?", "Garaje cubierto"], "query")

    assert vectors == [VECTOR_A, VECTOR_B]
    assert len(sent) == 1
    assert sent[0]["url"] == "https://api.x.ai/v1/embeddings"
    body = sent[0]["body"]
    assert body["model"] == "grok-embed-test"
    assert body["input"] == ["¿Tenéis parking?", "Garaje cubierto"]
    assert body["dimensions"] == DIM
    assert body["encoding_format"] == "float"
    assert isinstance(provider, EmbeddingProvider)
    assert provider.name == "xai"


def test_xai_provider_rejects_a_vector_of_the_wrong_dimension() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(200, json=_embedding_reply([[0.1, 0.2, 0.3]]))

    provider = XAIEmbeddingProvider("grok-embed-test", dimension=DIM, client=_xai_client(handler))
    with pytest.raises(EmbeddingError, match="dimension 3"):
        provider.embed(["hola"], "document")


def test_xai_provider_wraps_http_errors() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(404, json={"error": {"message": "model not found"}})

    provider = XAIEmbeddingProvider("grok-embed-test", dimension=DIM, client=_xai_client(handler))
    with pytest.raises(EmbeddingError, match="404"):
        provider.embed(["hola"], "document")


def test_openai_provider_embeds_with_dimensions_against_the_openai_api() -> None:
    sent: list[dict[str, Any]] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        sent.append({"url": str(request.url), "body": json.loads(request.content)})
        return httpx2.Response(200, json=_embedding_reply([VECTOR_A]))

    client = _xai_client(handler, base_url="https://api.openai.com/v1")
    provider = OpenAIEmbeddingProvider("text-embedding-3-small", dimension=DIM, client=client)

    assert provider.embed(["Garaje cubierto"], "document") == [VECTOR_A]
    assert sent[0]["url"] == "https://api.openai.com/v1/embeddings"
    assert sent[0]["body"]["model"] == "text-embedding-3-small"
    assert sent[0]["body"]["input"] == ["Garaje cubierto"]
    assert sent[0]["body"]["dimensions"] == DIM
    assert provider.name == "openai"
    assert isinstance(provider, EmbeddingProvider)


def test_openai_provider_wraps_http_errors() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(401, json={"error": {"message": "invalid api key"}})

    client = _xai_client(handler, base_url="https://api.openai.com/v1")
    provider = OpenAIEmbeddingProvider("text-embedding-3-small", dimension=DIM, client=client)
    with pytest.raises(EmbeddingError, match="openai embedding failed: HTTP 401"):
        provider.embed(["hola"], "query")


def test_factory_builds_the_openai_provider_with_text_embedding_3_small_by_default() -> None:
    settings = Settings(embedding_provider="openai", openai_api_key="k")
    provider = get_embedding_provider(settings)
    assert isinstance(provider, OpenAIEmbeddingProvider)
    assert (provider.model_id, provider.dimension) == ("text-embedding-3-small", 1024)
    assert embedding_model_id(settings) == "text-embedding-3-small"


def test_factory_needs_the_openai_key_for_openai_embeddings() -> None:
    with pytest.raises(ConfigurationError, match="EMBEDDING_PROVIDER=openai needs OPENAI_API_KEY"):
        get_embedding_provider(Settings(embedding_provider="openai"))


def test_settings_read_the_openai_embedding_model(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("EMBEDDING_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_EMBEDDING_MODEL", "text-embedding-3-large")
    settings = Settings.from_env()
    assert (settings.embedding_provider, settings.openai_embedding_model) == (
        "openai",
        "text-embedding-3-large",
    )


def test_factory_builds_the_xai_provider_from_settings() -> None:
    settings = Settings(
        embedding_provider="xai",
        xai_api_key="k",
        xai_embedding_model="grok-embed-test",
        embedding_dimension=1024,
    )
    provider = get_embedding_provider(settings)
    assert isinstance(provider, XAIEmbeddingProvider)
    assert (provider.model_id, provider.dimension) == ("grok-embed-test", 1024)
    assert embedding_model_id(settings) == "grok-embed-test"


@pytest.mark.parametrize(
    ("settings", "missing"),
    [
        (Settings(embedding_provider="xai", xai_api_key="k"), "XAI_EMBEDDING_MODEL"),
        (Settings(embedding_provider="xai", xai_embedding_model="m"), "XAI_API_KEY"),
    ],
)
def test_factory_names_the_missing_xai_embedding_variables(
    settings: Settings, missing: str
) -> None:
    with pytest.raises(ConfigurationError, match=missing):
        get_embedding_provider(settings)


def test_embedding_model_id_of_each_provider() -> None:
    assert embedding_model_id(Settings(embedding_provider="fake")) == "fake-hashing-v1"
    assert embedding_model_id(Settings(embedding_provider="bedrock")) == MODEL_ID


def test_settings_read_the_xai_embedding_model(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("EMBEDDING_PROVIDER", "xai")
    monkeypatch.setenv("XAI_EMBEDDING_MODEL", "grok-embed-test")
    settings = Settings.from_env()
    assert (settings.embedding_provider, settings.xai_embedding_model) == (
        "xai",
        "grok-embed-test",
    )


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
