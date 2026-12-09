"""Build the vector index from the corpus: ``python -m agent.rag.ingest [--rebuild]``.

Idempotent: chunk ids are stable (``<doc_id>#<n>``), chunks are upserted and ids that no
longer exist in the corpus are deleted. ``--rebuild`` drops and recreates the collection, which
is required after changing the embedding provider, model or dimension.
"""

import argparse
import sys
from dataclasses import dataclass
from pathlib import Path

from agent.providers.embeddings import EmbeddingError
from agent.providers.factory import get_embedding_provider
from agent.rag.chunking import chunk_documents
from agent.rag.corpus import CorpusDocument, CorpusError, load_corpus
from agent.rag.vector_store import ChromaVectorStore, EmbeddingMismatchError
from agent.settings import ConfigurationError, Settings

DEFAULT_CORPUS_DIR = Path("data/corpus")


@dataclass(frozen=True)
class IngestReport:
    documents: int
    chunks: int
    deleted: int
    max_tokens: int


def ingest(documents: list[CorpusDocument], store: ChromaVectorStore) -> IngestReport:
    chunks = chunk_documents(documents)
    stale = store.ids() - {chunk.chunk_id for chunk in chunks}
    store.upsert(chunks)
    store.delete(stale)
    return IngestReport(
        documents=len(documents),
        chunks=len(chunks),
        deleted=len(stale),
        max_tokens=max((chunk.approx_tokens for chunk in chunks), default=0),
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--rebuild", action="store_true", help="drop and recreate the index")
    parser.add_argument("--corpus", type=Path, default=DEFAULT_CORPUS_DIR)
    args = parser.parse_args(argv)
    try:
        settings = Settings.from_env()
        embedder = get_embedding_provider(settings)
        documents = load_corpus(args.corpus)
        store = ChromaVectorStore.open(
            settings.chroma_path,
            embedder,
            collection=settings.chroma_collection,
            rebuild=args.rebuild,
        )
        report = ingest(documents, store)
    except (ConfigurationError, CorpusError, EmbeddingMismatchError, EmbeddingError) as error:
        print(f"ingest failed: {error}", file=sys.stderr)
        return 2
    print(
        f"indexed {report.documents} documents, {report.chunks} chunks "
        f"(max ~{report.max_tokens} tokens, {report.deleted} stale removed) into "
        f"{settings.chroma_path} with {embedder.name}/{embedder.model_id} "
        f"dimension {embedder.dimension}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
