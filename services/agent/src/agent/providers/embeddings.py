"""Embedding providers: Bedrock Titan V2, OpenAI, xAI and a deterministic fake for CI."""

import hashlib
import json
import math
import re
import unicodedata
from typing import TYPE_CHECKING, Any, Literal, Protocol, runtime_checkable

import boto3
import openai
from botocore.exceptions import BotoCoreError, ClientError

from agent.providers.xai import XAI_BASE_URL

if TYPE_CHECKING:
    from mypy_boto3_bedrock_runtime import BedrockRuntimeClient

InputType = Literal["document", "query"]

TITAN_V2_DIMENSIONS = (256, 512, 1024)
# Texts per POST /v1/embeddings; xAI does not document a limit, OpenAI accepts up to 2048.
EMBEDDING_BATCH_SIZE = 64


class EmbeddingError(RuntimeError):
    """The provider failed or returned an unexpected vector."""


@runtime_checkable
class EmbeddingProvider(Protocol):
    """Turns texts into vectors. Changing provider, model or dimension requires reindexing."""

    name: str
    model_id: str
    dimension: int

    def embed(self, texts: list[str], input_type: InputType) -> list[list[float]]: ...


class BedrockEmbeddingProvider:
    """Titan Text Embeddings V2 through ``InvokeModel`` in the configured region (Q-010).

    Titan V2 takes one text per call and has no document/query distinction, so ``input_type``
    is accepted for interface compatibility and ignored.
    """

    name = "bedrock"

    def __init__(
        self,
        model_id: str,
        dimension: int = 1024,
        region: str | None = None,
        client: "BedrockRuntimeClient | Any | None" = None,
    ) -> None:
        if dimension not in TITAN_V2_DIMENSIONS:
            raise ValueError(f"Titan V2 dimension must be one of {TITAN_V2_DIMENSIONS}")
        self.model_id = model_id
        self.dimension = dimension
        self._client = client or boto3.client("bedrock-runtime", region_name=region)

    def embed(self, texts: list[str], input_type: InputType) -> list[list[float]]:
        return [self._embed_one(text) for text in texts]

    def _embed_one(self, text: str) -> list[float]:
        body = json.dumps({"inputText": text, "dimensions": self.dimension, "normalize": True})
        try:
            response = self._client.invoke_model(
                modelId=self.model_id,
                contentType="application/json",
                accept="application/json",
                body=body,
            )
            payload = json.loads(response["body"].read())
        except ClientError as error:
            code = error.response.get("Error", {}).get("Code", "unknown")
            raise EmbeddingError(f"Bedrock embedding failed: {code}") from error
        except BotoCoreError as error:
            raise EmbeddingError(f"Bedrock embedding failed: {error}") from error
        vector = [float(value) for value in payload.get("embedding") or []]
        if len(vector) != self.dimension:
            raise EmbeddingError(
                f"unexpected embedding dimension {len(vector)}, expected {self.dimension}"
            )
        return vector


class OpenAIEmbeddingProvider:
    """OpenAI ``POST /v1/embeddings`` (docs/decisions.md D-021); xAI reuses it (D-020).

    Sends ``dimensions`` so the index keeps EMBEDDING_DIMENSION (``text-embedding-3-*``
    shorten their vectors natively). Neither OpenAI nor xAI documents query or passage
    prefixes, so ``input_type`` is accepted for interface compatibility and ignored.
    """

    name = "openai"
    base_url: str | None = None
    """None: the OpenAI API (or OPENAI_BASE_URL)."""

    def __init__(
        self,
        model_id: str,
        dimension: int = 1024,
        api_key: str | None = None,
        *,
        client: openai.OpenAI | None = None,
    ) -> None:
        self.model_id = model_id
        self.dimension = dimension
        self._client = client or openai.OpenAI(
            api_key=api_key, base_url=self.base_url, max_retries=2
        )

    def embed(self, texts: list[str], input_type: InputType) -> list[list[float]]:
        vectors: list[list[float]] = []
        for start in range(0, len(texts), EMBEDDING_BATCH_SIZE):
            vectors.extend(self._embed_batch(texts[start : start + EMBEDDING_BATCH_SIZE]))
        return vectors

    def _embed_batch(self, texts: list[str]) -> list[list[float]]:
        try:
            response = self._client.embeddings.create(
                model=self.model_id,
                input=texts,
                dimensions=self.dimension,
                encoding_format="float",
            )
        except openai.APIStatusError as error:
            raise EmbeddingError(
                f"{self.name} embedding failed: HTTP {error.status_code}: {error.message}"
            ) from error
        except openai.APIError as error:
            raise EmbeddingError(f"{self.name} embedding failed: {error}") from error
        vectors = [
            [float(value) for value in item.embedding]
            for item in sorted(response.data, key=lambda item: item.index)
        ]
        for vector in vectors:
            if len(vector) != self.dimension:
                raise EmbeddingError(
                    f"unexpected embedding dimension {len(vector)}, expected {self.dimension}: "
                    "set EMBEDDING_DIMENSION to the model's size and run make ingest"
                )
        return vectors


class XAIEmbeddingProvider(OpenAIEmbeddingProvider):
    """xAI ``POST /v1/embeddings`` (D-020). The account has no embedding models today (Q-034)."""

    name = "xai"
    base_url = XAI_BASE_URL


_TOKEN = re.compile(r"[a-z0-9ñ]+")

# Function words of es, gl and en that carry no topic; dropping them sharpens lexical matches.
_STOPWORDS_ES = ["a", "al", "con", "de", "del", "el", "en", "es", "esta", "este", "hay", "la"]
_STOPWORDS_ES += ["las", "lo", "los", "mi", "para", "pero", "por", "que", "se", "sin", "su"]
_STOPWORDS_ES += ["sus", "te", "tu", "un", "una", "y", "ya"]
_STOPWORDS_GL = ["as", "da", "das", "do", "dos", "e", "era", "na", "nas", "no", "nos", "o", "os"]
_STOPWORDS_GL += ["unha", "uns"]
_STOPWORDS_EN = ["an", "and", "are", "at", "be", "can", "do", "for", "from", "i", "in", "is"]
_STOPWORDS_EN += ["it", "of", "on", "or", "the", "to", "what", "with", "you", "your"]
_STOPWORDS = frozenset(_STOPWORDS_ES + _STOPWORDS_GL + _STOPWORDS_EN)


def _normalise(text: str) -> list[str]:
    decomposed = unicodedata.normalize("NFKD", text.casefold().replace("ñ", "n"))
    plain = "".join(char for char in decomposed if not unicodedata.combining(char))
    tokens = [token for token in _TOKEN.findall(plain) if token not in _STOPWORDS]
    # Crude plural folding (perros -> perro, rooms -> room) so singular and plural match.
    return [token[:-1] if len(token) > 3 and token.endswith("s") else token for token in tokens]


class FakeEmbeddingProvider:
    """Deterministic hashing embedder: no network, no model download, same output everywhere.

    Each word and each character trigram of the word (accents and case removed) is hashed with
    BLAKE2 into a signed bucket; the vector is L2-normalised. It captures lexical overlap only,
    which is enough for CI tests where the query shares words with the expected chunk.
    """

    name = "fake"
    model_id = "fake-hashing-v1"

    def __init__(self, dimension: int = 384) -> None:
        if dimension < 2:
            raise ValueError("dimension must be at least 2")
        self.dimension = dimension

    def embed(self, texts: list[str], input_type: InputType) -> list[list[float]]:
        return [self._embed_one(text) for text in texts]

    def _embed_one(self, text: str) -> list[float]:
        vector = [0.0] * self.dimension
        for word in _normalise(text):
            self._add(vector, f"w:{word}", 1.0)
            padded = f"#{word}#"
            for start in range(len(padded) - 2):
                self._add(vector, f"t:{padded[start : start + 3]}", 0.5)
        norm = math.sqrt(sum(value * value for value in vector))
        if norm == 0.0:
            vector[0] = 1.0
            return vector
        return [value / norm for value in vector]

    def _add(self, vector: list[float], feature: str, weight: float) -> None:
        digest = hashlib.blake2b(feature.encode(), digest_size=8).digest()
        number = int.from_bytes(digest, "big")
        sign = 1.0 if number & 1 else -1.0
        vector[(number >> 1) % self.dimension] += sign * weight
