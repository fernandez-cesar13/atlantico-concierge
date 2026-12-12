"""Retriever: top-k chunks with cosine scores and the ``min_score`` threshold (spec 5.2).

Chunks below ``min_score`` are dropped. If none is left, the context is ``insufficient`` and
the prompt must take the "I don't know" path. Suspicious chunks (spec 8.5) are excluded unless
``include_suspicious`` is set.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from itertools import zip_longest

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
        also: Sequence[str] = (),
        message: str | None = None,
        k: int | None = None,
        filters: Filters | None = None,
        include_suspicious: bool = False,
        apply_threshold: bool = True,
    ) -> RetrievalResult:
        """Top-k chunks for ``query`` (and ``also``, merged by best score).

        ``message`` is the guest message alone when ``query`` also carries earlier turns
        (Q-039): its ranking shares the top-k slots with that of ``query`` by turns, so a
        change of topic is not drowned by the history.
        """
        where: Filters = dict(filters or {})
        if not include_suspicious:
            where["suspicious"] = False
        limit = k or self.top_k
        ranked = self._ranked([query, *also], limit, where)
        if message is not None and message != query:
            ranked = _interleave(ranked, self._ranked([message], limit, where))
        candidates = sorted(ranked[:limit], key=lambda scored: scored.score, reverse=True)
        threshold = self.min_score if apply_threshold else float("-inf")
        return RetrievalResult(
            query=query,
            min_score=self.min_score,
            candidates=candidates,
            chunks=[scored for scored in candidates if scored.score >= threshold],
        )

    def _ranked(self, texts: Sequence[str], limit: int, where: Filters) -> list[ScoredChunk]:
        """Chunks of several queries, best first; each chunk keeps its best score (D-024)."""
        best: dict[str, ScoredChunk] = {}
        for text in texts:
            for scored in self.store.query(text, limit, where):
                kept = best.get(scored.chunk.chunk_id)
                if kept is None or scored.score > kept.score:
                    best[scored.chunk.chunk_id] = scored
        return sorted(best.values(), key=lambda scored: scored.score, reverse=True)


def _interleave(first: list[ScoredChunk], second: list[ScoredChunk]) -> list[ScoredChunk]:
    """One chunk of each ranking in turn, ``first`` leading.

    A chunk in both rankings keeps its first place and its best score.
    """
    merged: dict[str, ScoredChunk] = {}
    for pair in zip_longest(first, second):
        for scored in pair:
            if scored is None:
                continue
            kept = merged.get(scored.chunk.chunk_id)
            if kept is None or scored.score > kept.score:
                merged[scored.chunk.chunk_id] = scored
    return list(merged.values())
