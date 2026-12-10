"""Retriever: top-k chunks with cosine scores and the ``min_score`` threshold (spec 5.2).

Chunks below ``min_score`` are dropped. If none is left, the context is ``insufficient`` and
the prompt must take the "I don't know" path. Suspicious chunks (spec 8.5) are excluded unless
``include_suspicious`` is set.
"""

from dataclasses import dataclass, field

from agent.rag.models import Filters, ScoredChunk
from agent.rag.vector_store import VectorStore
from agent.settings import Settings


@dataclass(frozen=True)
class RetrievalResult:
    query: str
    min_score: float
    candidates: list[ScoredChunk] = field(default_factory=list)
    """Top-k chunks before the threshold, best first."""
    chunks: list[ScoredChunk] = field(default_factory=list)
    """Chunks at or above ``min_score``, best first: the context for the model."""

    @property
    def best_score(self) -> float | None:
        return self.candidates[0].score if self.candidates else None

    @property
    def insufficient(self) -> bool:
        return not self.chunks


class Retriever:
    def __init__(self, store: VectorStore, top_k: int = 5, min_score: float = 0.35) -> None:
        self.store = store
        self.top_k = top_k
        self.min_score = min_score

    @classmethod
    def from_settings(cls, store: VectorStore, settings: Settings) -> "Retriever":
        return cls(store, top_k=settings.rag_top_k, min_score=settings.rag_min_score)

    def retrieve(
        self,
        query: str,
        *,
        k: int | None = None,
        filters: Filters | None = None,
        include_suspicious: bool = False,
        apply_threshold: bool = True,
    ) -> RetrievalResult:
        where: Filters = dict(filters or {})
        if not include_suspicious:
            where["suspicious"] = False
        candidates = sorted(
            self.store.query(query, k or self.top_k, where),
            key=lambda scored: scored.score,
            reverse=True,
        )
        threshold = self.min_score if apply_threshold else float("-inf")
        return RetrievalResult(
            query=query,
            min_score=self.min_score,
            candidates=candidates,
            chunks=[scored for scored in candidates if scored.score >= threshold],
        )
