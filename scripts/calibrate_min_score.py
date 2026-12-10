"""Print retrieval scores of 15 answerable and 10 unanswerable questions to calibrate RAG_MIN_SCORE.

Uses the index built by ``make ingest`` and the agent settings (EMBEDDING_PROVIDER, CHROMA_PATH):

    uv run --env-file .env python scripts/calibrate_min_score.py

Each question costs one embedding call with EMBEDDING_PROVIDER=bedrock or xai (25 short texts:
well below 0.001 USD). The suggested threshold is printed; record the chosen value
in docs/decisions.md and .env.example.
"""

import argparse
import io
import math
import sys
from dataclasses import dataclass

from agent.providers.embeddings import EmbeddingError
from agent.providers.factory import get_embedding_provider
from agent.rag.retriever import Retriever
from agent.rag.vector_store import ChromaVectorStore, EmbeddingMismatchError
from agent.settings import ConfigurationError, Settings


@dataclass(frozen=True)
class Question:
    lang: str
    text: str
    answerable: bool


# The first 15 answerable questions are those of the live retrieval test of milestone 2.
ANSWERABLE = [
    Question("es", "¿Cuánto cuesta dejar el coche en el garaje del hotel?", True),
    Question("es", "¿Puedo llevar a mi perro al hotel?", True),
    Question("es", "¿Qué pasa si cancelo la reserva el día antes de llegar?", True),
    Question("es", "¿Qué platos hay en el menú de ejemplo del restaurante?", True),
    Question("es", "¿Cuántos minutos se tarda a pie al Casco Vello?", True),
    Question("es", "¿Qué hago si hay una emergencia médica?", True),
    Question("es", "¿Puedo quedarme en la habitación hasta las 15:00 el día de salida?", True),
    Question("en", "What time is check-in and check-out?", True),
    Question("en", "How much does a suite cost per night?", True),
    Question("en", "Is there a gym and when is it open?", True),
    Question("en", "Can I get an invoice for my stay?", True),
    Question("gl", "Cantos minutos hai a pé ata O Berbés?", True),
    Question("gl", "Que fago se esquezo algo no hotel?", True),
    Question("gl", "Podo cargar o meu coche eléctrico no garaxe?", True),
    Question("gl", "Canto custa por noite a habitación familiar?", True),
    # Neighbourhood guide, from the manual test of 2026-12-10 (short, vague, cross-lingual).
    Question("en", "Are there any good restaurants nearby?", True),
    Question("en", "What neighbourhoods are close to the hotel?", True),
    Question("es", "¿Qué barrios hay cerca del hotel?", True),
    Question("es", "¿Hay buenos restaurantes cerca del hotel?", True),
]

# Not covered by data/corpus (checked with grep): near misses and out-of-domain questions.
UNANSWERABLE = [
    Question("es", "¿Tenéis piscina exterior?", False),
    Question("es", "¿Se puede alquilar una bicicleta en el hotel?", False),
    Question("es", "¿Hay un cajero automático en el hotel?", False),
    Question("es", "¿Ofrecéis servicio de niñera?", False),
    Question("es", "¿Cuál es la capital de Mongolia?", False),
    Question("en", "Do you have a karaoke or a nightclub?", False),
    Question("en", "Can I play golf near the hotel?", False),
    Question("en", "Is there a minibar in the rooms?", False),
    Question("gl", "Hai ferry para as Illas Cíes desde o hotel?", False),
    Question("gl", "Tedes menú sen glute?", False),
]

QUESTIONS = ANSWERABLE + UNANSWERABLE


@dataclass(frozen=True)
class Suggestion:
    threshold: float
    separable: bool
    correct: int
    total: int


def suggest_threshold(answerable: list[float], unanswerable: list[float]) -> Suggestion:
    """The threshold that best separates the best scores of both groups.

    If every answerable score is above every unanswerable one, the midpoint of the gap.
    Otherwise the candidate that classifies the most questions right; ties go to the lowest
    threshold, because hiding a real answer is worse than one extra "I don't know" check.
    """
    total = len(answerable) + len(unanswerable)
    if answerable and unanswerable and min(answerable) > max(unanswerable):
        midpoint = round((min(answerable) + max(unanswerable)) / 2, 3)
        return Suggestion(midpoint, True, total, total)

    def correct(threshold: float) -> int:
        return sum(score >= threshold for score in answerable) + sum(
            score < threshold for score in unanswerable
        )

    # Rounded down, so a candidate never lands above the score it comes from.
    candidates = sorted({math.floor(score * 1000) / 1000 for score in answerable + unanswerable})
    best = max(candidates, key=lambda threshold: (correct(threshold), -threshold))
    return Suggestion(best, False, correct(best), total)


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(encoding="utf-8")  # Windows consoles default to cp1252
    parser = argparse.ArgumentParser(description="Calibrate RAG_MIN_SCORE.")
    parser.parse_args(argv)
    try:
        settings = Settings.from_env()
        embedder = get_embedding_provider(settings)
        store = ChromaVectorStore.open(
            settings.chroma_path, embedder, collection=settings.chroma_collection
        )
        if store.count() == 0:
            print(f"the index at {settings.chroma_path} is empty: run make ingest", file=sys.stderr)
            return 2
        retriever = Retriever(store, top_k=1, min_score=settings.rag_min_score)
        rows = []
        for question in QUESTIONS:
            result = retriever.retrieve(question.text, apply_threshold=False)
            best = result.candidates[0]
            rows.append((question, best.score, best.chunk.chunk_id))
    except (ConfigurationError, EmbeddingMismatchError, EmbeddingError) as error:
        print(f"calibration failed: {error}", file=sys.stderr)
        return 2

    print(f"embeddings: {embedder.name}/{embedder.model_id} dimension {embedder.dimension}")
    print(f"current RAG_MIN_SCORE: {settings.rag_min_score}\n")
    print(f"{'group':<13} {'lang':<4} {'best':>6}  {'top chunk':<32} question")
    for question, score, chunk_id in sorted(rows, key=lambda row: -row[1]):
        group = "answerable" if question.answerable else "UNANSWERABLE"
        print(f"{group:<13} {question.lang:<4} {score:6.3f}  {chunk_id:<32} {question.text}")

    answerable = [score for question, score, _ in rows if question.answerable]
    unanswerable = [score for question, score, _ in rows if not question.answerable]
    suggestion = suggest_threshold(answerable, unanswerable)
    print(
        f"\nanswerable:   min {min(answerable):.3f}  max {max(answerable):.3f}"
        f"\nunanswerable: min {min(unanswerable):.3f}  max {max(unanswerable):.3f}"
        f"\nsuggested RAG_MIN_SCORE: {suggestion.threshold:.3f} "
        f"({'separable' if suggestion.separable else 'overlapping'}, "
        f"{suggestion.correct}/{suggestion.total} questions on the right side)"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
