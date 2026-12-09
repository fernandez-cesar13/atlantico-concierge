"""Show the chunks retrieved for a question: ``python -m agent.rag.try_query "pregunta"``.

Uses the index built by ``make ingest`` and the same settings as the agent (EMBEDDING_PROVIDER,
CHROMA_PATH, RAG_TOP_K, RAG_MIN_SCORE).
"""

import argparse
import io
import sys

from agent.providers.embeddings import EmbeddingError
from agent.providers.factory import get_embedding_provider
from agent.rag.models import Filters
from agent.rag.retriever import Retriever
from agent.rag.vector_store import ChromaVectorStore, EmbeddingMismatchError
from agent.settings import ConfigurationError, Settings

PREVIEW_CHARS = 160


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(encoding="utf-8")  # Windows consoles default to cp1252
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("question")
    parser.add_argument("--k", type=int, default=None, help="number of chunks (RAG_TOP_K)")
    parser.add_argument("--lang", choices=["es", "en", "gl"], help="only chunks in a language")
    parser.add_argument("--include-suspicious", action="store_true")
    args = parser.parse_args(argv)
    try:
        settings = Settings.from_env()
        store = ChromaVectorStore.open(
            settings.chroma_path,
            get_embedding_provider(settings),
            collection=settings.chroma_collection,
        )
        if store.count() == 0:
            print(f"the index at {settings.chroma_path} is empty: run make ingest", file=sys.stderr)
            return 2
        filters: Filters = {"lang": args.lang} if args.lang else {}
        result = Retriever.from_settings(store, settings).retrieve(
            args.question,
            k=args.k,
            filters=filters,
            include_suspicious=args.include_suspicious,
        )
    except (ConfigurationError, EmbeddingMismatchError, EmbeddingError) as error:
        print(f"try_query failed: {error}", file=sys.stderr)
        return 2
    status = "INSUFFICIENT" if result.insufficient else "OK"
    print(f"query: {result.query}")
    print(f"context: {status} (min_score {result.min_score:.2f}, best {result.best_score:.3f})")
    for rank, scored in enumerate(result.candidates, start=1):
        chunk = scored.chunk
        mark = "" if scored in result.chunks else "  (below min_score)"
        flag = f"  [suspicious: {chunk.suspicious_reason}]" if chunk.suspicious else ""
        print(f"{rank:>2}. {scored.score:.3f}  {chunk.chunk_id}  [{chunk.lang}]{mark}{flag}")
        body = " ".join(chunk.text.split("\n\n", 1)[-1].split())
        print(f"    {chunk.title} > {chunk.section}: {body[:PREVIEW_CHARS]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
