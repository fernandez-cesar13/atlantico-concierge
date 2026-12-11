"""Build the vector index from the corpus: ``python -m agent.rag.ingest [--rebuild|--if-empty]``.

Idempotent: chunk ids are stable (``<doc_id>#<n>``), chunks are upserted and ids that no
longer exist in the corpus are deleted. ``--rebuild`` drops and recreates the collection, which
is required after changing the embedding provider, model or dimension. ``--if-empty`` only
indexes when the collection has no chunks: the Compose ``ingest`` job runs it on every start.
"""

import argparse
import io
import logging
import sys
from dataclasses import dataclass
from pathlib import Path

from agent.guardrails.injection import detect_document_injection
from agent.providers.embeddings import EmbeddingError
from agent.providers.factory import get_embedding_provider
from agent.rag.chunking import chunk_documents
from agent.rag.corpus import CorpusDocument, CorpusError, load_corpus
from agent.rag.models import Chunk
from agent.rag.vector_store import ChromaVectorStore, EmbeddingMismatchError
from agent.settings import ConfigurationError, Settings

DEFAULT_CORPUS_DIR = Path("data/corpus")

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class IngestReport:
    documents: int
    chunks: int
    deleted: int
    max_tokens: int
    suspicious: tuple[str, ...] = ()


def mark_suspicious(chunks: list[Chunk]) -> list[Chunk]:
    """Flag chunks that look like instructions to an assistant (spec 8.5, document layer)."""
    marked = []
    for chunk in chunks:
        reason = detect_document_injection(chunk.text)
        if reason:
            logger.warning(
                "guardrail.suspicious_chunk chunk_id=%s reason=%s", chunk.chunk_id, reason
            )
            chunk = chunk.model_copy(update={"suspicious": True, "suspicious_reason": reason})
        marked.append(chunk)
    return marked


def ingest(documents: list[CorpusDocument], store: ChromaVectorStore) -> IngestReport:
    chunks = mark_suspicious(chunk_documents(documents))
    stale = store.ids() - {chunk.chunk_id for chunk in chunks}
    store.upsert(chunks)
    store.delete(stale)
    return IngestReport(
        documents=len(documents),
        chunks=len(chunks),
        deleted=len(stale),
        max_tokens=max((chunk.approx_tokens for chunk in chunks), default=0),
        suspicious=tuple(chunk.chunk_id for chunk in chunks if chunk.suspicious),
    )


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(encoding="utf-8")  # Windows consoles default to cp1252
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--rebuild", action="store_true", help="drop and recreate the index")
    modes.add_argument("--if-empty", action="store_true", help="do nothing if the index has chunks")
    parser.add_argument("--corpus", type=Path, default=DEFAULT_CORPUS_DIR)
    args = parser.parse_args(argv)
    try:
        settings = Settings.from_env()
        embedder = get_embedding_provider(settings)
        store = ChromaVectorStore.open(
            settings.chroma_path,
            embedder,
            collection=settings.chroma_collection,
            rebuild=args.rebuild,
        )
        if args.if_empty and (existing := store.count()):
            print(f"{settings.chroma_path} already has {existing} chunks: nothing to do")
            return 0
        report = ingest(load_corpus(args.corpus), store)
    except (ConfigurationError, CorpusError, EmbeddingMismatchError, EmbeddingError) as error:
        print(f"ingest failed: {error}", file=sys.stderr)
        return 2
    print(
        f"indexed {report.documents} documents, {report.chunks} chunks "
        f"(max ~{report.max_tokens} tokens, {report.deleted} stale removed) into "
        f"{settings.chroma_path} with {embedder.name}/{embedder.model_id} "
        f"dimension {embedder.dimension}"
    )
    if report.suspicious:
        print(f"suspicious chunks (excluded from retrieval): {', '.join(report.suspicious)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
