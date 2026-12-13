"""Vector store interface and its embedded Chroma implementation (docs/decisions.md D-001)."""

from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any, Protocol, cast, runtime_checkable

import chromadb
from chromadb.api import ClientAPI
from chromadb.api.models.Collection import Collection
from chromadb.config import Settings as ChromaSettings

from agent.providers.embeddings import EmbeddingProvider
from agent.rag.models import Chunk, Filters, MetadataValue, ScoredChunk

BATCH_SIZE = 64


class EmbeddingMismatchError(RuntimeError):
    """The index was built with another embedding provider, model or dimension."""


@runtime_checkable
class VectorStore(Protocol):
    def upsert(self, chunks: list[Chunk]) -> None: ...

    def query(self, text: str, k: int, filters: Filters | None = None) -> list[ScoredChunk]: ...

    def reset(self) -> None: ...


class ChromaVectorStore:
    """Persistent (or in-memory when ``path`` is None) Chroma collection with cosine distance.

    The collection metadata records the embedding provider, model and dimension; opening it
    with a different embedder raises :class:`EmbeddingMismatchError` unless ``rebuild`` is set.
    Embeddings are always computed here, never by Chroma (no model download).
    """

    def __init__(self, client: ClientAPI, name: str, embedder: EmbeddingProvider) -> None:
        self._client = client
        self._name = name
        self._embedder = embedder
        self._collection = self._get_or_create()

    @classmethod
    def open(
        cls,
        path: Path | None,
        embedder: EmbeddingProvider,
        *,
        collection: str = "hotel_corpus",
        rebuild: bool = False,
    ) -> "ChromaVectorStore":
        settings = ChromaSettings(anonymized_telemetry=False)
        client = (
            chromadb.PersistentClient(path=str(path), settings=settings)
            if path is not None
            else chromadb.EphemeralClient(settings=settings)
        )
        if rebuild and collection in {c.name for c in client.list_collections()}:
            client.delete_collection(collection)
        store = cls(client, collection, embedder)
        store.check_compatible()
        return store

    def _expected_info(self) -> dict[str, MetadataValue]:
        return {
            "embedding_provider": self._embedder.name,
            "embedding_model": self._embedder.model_id,
            "dimension": self._embedder.dimension,
        }

    def _get_or_create(self) -> Collection:
        return self._client.get_or_create_collection(
            self._name,
            metadata=self._expected_info(),
            configuration={"hnsw": {"space": "cosine"}},
            embedding_function=None,
        )

    def embedding_info(self) -> dict[str, MetadataValue]:
        metadata = self._collection.metadata or {}
        return {key: metadata[key] for key in self._expected_info() if key in metadata}

    def check_compatible(self) -> None:
        found, expected = self.embedding_info(), self._expected_info()
        if found != expected:
            raise EmbeddingMismatchError(
                f"collection {self._name!r} was built with {found}, but the configured "
                f"embedder is {expected}; reindex with `python -m agent.rag.ingest --rebuild`"
            )

    def upsert(self, chunks: list[Chunk]) -> None:
        for start in range(0, len(chunks), BATCH_SIZE):
            batch = chunks[start : start + BATCH_SIZE]
            vectors = self._embedder.embed([c.embedding_text for c in batch], input_type="document")
            self._collection.upsert(
                ids=[c.chunk_id for c in batch],
                embeddings=cast(Any, vectors),
                documents=[c.text for c in batch],
                metadatas=[_metadata(c) for c in batch],
            )

    def query(self, text: str, k: int, filters: Filters | None = None) -> list[ScoredChunk]:
        count = self.count()
        if count == 0 or k <= 0:
            return []
        (vector,) = self._embedder.embed([text], input_type="query")
        result = self._collection.query(
            query_embeddings=cast(Any, [vector]),
            n_results=min(k, count),
            where=cast(Any, _where(filters)),
            include=cast(Any, ["documents", "metadatas", "distances"]),
        )
        ids = result["ids"][0]
        documents = (result["documents"] or [[]])[0]
        metadatas = (result["metadatas"] or [[]])[0]
        distances = (result["distances"] or [[]])[0]
        return [
            ScoredChunk(chunk=_chunk(chunk_id, document, meta), score=1.0 - float(distance))
            for chunk_id, document, meta, distance in zip(
                ids, documents, metadatas, distances, strict=True
            )
        ]

    def reset(self) -> None:
        self._client.delete_collection(self._name)
        self._collection = self._get_or_create()

    def count(self) -> int:
        return self._collection.count()

    def ids(self) -> set[str]:
        return set(self._collection.get(include=[])["ids"])

    def delete(self, ids: Iterable[str]) -> None:
        to_delete = list(ids)
        if to_delete:
            self._collection.delete(ids=to_delete)


def _metadata(chunk: Chunk) -> dict[str, MetadataValue]:
    return chunk.model_dump(exclude={"chunk_id", "text", "search_text"})


def _chunk(chunk_id: str, document: str | None, meta: Mapping[str, Any] | None) -> Chunk:
    return Chunk.model_validate({**(meta or {}), "chunk_id": chunk_id, "text": document or ""})


def _where(filters: Filters | None) -> dict[str, Any] | None:
    if not filters:
        return None
    clauses = [{key: value} for key, value in filters.items()]
    return clauses[0] if len(clauses) == 1 else {"$and": clauses}
