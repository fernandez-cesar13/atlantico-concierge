"""Regression of the demo conversation of 2026-12-13 (Q-041), with recorded real embeddings.

The agent said it did not know the check-in time because ``faq_general#1`` ranked 6th, just
outside the top 5.
"""

import pytest

from agent.core.history import retrieval_query
from agent.rag.corpus import load_corpus
from agent.rag.ingest import ingest
from agent.rag.retriever import Retriever
from agent.rag.vector_store import ChromaVectorStore
from agent.settings import REPO_ROOT
from eval.embeddings import CachedEmbeddings, cache_path
from eval.run import DEFAULT_CASSETTE_DIR

GREETING = "Hola buenos días!"
QUESTION = "A que hora puedo entrar el dia de mi reserva?"


@pytest.fixture(scope="module")
def retriever(tmp_path_factory: pytest.TempPathFactory) -> Retriever:
    embedder = CachedEmbeddings(cache_path(DEFAULT_CASSETTE_DIR, "text-embedding-3-small"))
    store = ChromaVectorStore.open(tmp_path_factory.mktemp("index") / "chroma", embedder)
    ingest(load_corpus(REPO_ROOT / "data" / "corpus"), store)
    return Retriever(store, top_k=5, min_score=0.52)


@pytest.mark.parametrize(
    "previous",
    [[], [GREETING], [GREETING, QUESTION], [GREETING, QUESTION, QUESTION]],
    ids=["alone", "after a greeting", "asked twice", "asked three times"],
)
def test_the_check_in_time_is_the_best_excerpt(retriever: Retriever, previous: list[str]) -> None:
    result = retriever.retrieve(retrieval_query(previous, QUESTION), message=QUESTION)
    assert result.chunks[0].chunk.chunk_id == "faq_general#1"
    assert "15:00" in result.chunks[0].chunk.text
