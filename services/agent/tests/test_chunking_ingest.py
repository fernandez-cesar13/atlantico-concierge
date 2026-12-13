"""Acceptance tests for milestone 2 (T2.3): chunking and idempotent ingestion."""

from datetime import date
from pathlib import Path

import pytest

from agent.providers.embeddings import FakeEmbeddingProvider
from agent.rag.chunking import approx_tokens, chunk_document, chunk_documents
from agent.rag.corpus import CorpusDocument, load_corpus
from agent.rag.ingest import ingest, main
from agent.rag.models import Chunk
from agent.rag.vector_store import ChromaVectorStore

ROOT = Path(__file__).resolve().parents[3]
CORPUS_DIR = ROOT / "data" / "corpus"


def _document(body: str, doc_id: str = "doc") -> CorpusDocument:
    return CorpusDocument(
        doc_id=doc_id,
        title="Título",
        lang="es",
        doc_type="policy",
        updated=date(2026, 12, 9),
        body=body,
        source=Path(f"{doc_id}.md"),
    )


# Chunking -----------------------------------------------------------------------------------


def test_one_chunk_per_section_with_title_and_section_header() -> None:
    body = "# Título\n\nIntroducción breve.\n\n## Primera\n\nUno.\n\n## Segunda\n\nDos.\n"
    chunks = chunk_document(_document(body))
    assert [c.chunk_id for c in chunks] == ["doc#1", "doc#2"]
    assert [c.section for c in chunks] == ["Primera", "Segunda"]
    assert chunks[0].text.startswith("Título > Primera\n")
    assert "Introducción breve." in chunks[0].text
    assert "Dos." in chunks[1].text and "Uno." not in chunks[1].text
    assert all(c.doc_id == "doc" and c.lang == "es" and c.doc_type == "policy" for c in chunks)


def test_the_introduction_is_read_by_the_model_but_not_embedded() -> None:
    """Q-041: a generic introduction blurred the vector of the first section."""
    body = "# Título\n\nIntroducción breve.\n\n## Primera\n\nUno.\n\n## Segunda\n\nDos.\n"
    first, second = chunk_document(_document(body))
    assert "Introducción breve." in first.text
    assert first.embedding_text == "Título > Primera\n\nUno."
    assert second.embedding_text == second.text


def test_an_introduction_with_nothing_after_it_is_embedded() -> None:
    (only,) = chunk_document(_document("Introducción breve.\n\n## Vacía\n"))
    assert "Introducción breve." in only.embedding_text


def test_a_document_without_sections_is_a_single_chunk() -> None:
    chunks = chunk_document(_document("Solo un párrafo."))
    assert [c.chunk_id for c in chunks] == ["doc#1"]
    assert chunks[0].section == "Título"


def test_long_sections_are_split_with_overlap() -> None:
    words = [f"palabra{n}" for n in range(600)]
    chunks = chunk_document(_document("## Larga\n\n" + " ".join(words)), max_tokens=400)
    assert len(chunks) > 1
    assert all(c.approx_tokens <= 400 for c in chunks)
    first_tail = chunks[0].text.split()[-3:]
    assert all(word in chunks[1].text.split() for word in first_tail)
    covered = {w for c in chunks for w in c.text.split()}
    assert set(words) <= covered


def test_approx_tokens_is_about_four_characters_per_token() -> None:
    assert approx_tokens("") == 0
    assert approx_tokens("abcd") == 1
    assert approx_tokens("abcde") == 2


@pytest.fixture(scope="module")
def corpus_chunks() -> list[Chunk]:
    return chunk_documents(load_corpus(CORPUS_DIR))


def test_corpus_has_between_80_and_120_chunks(corpus_chunks: list[Chunk]) -> None:
    assert 80 <= len(corpus_chunks) <= 120


def test_no_chunk_is_above_500_approximate_tokens(corpus_chunks: list[Chunk]) -> None:
    assert max(c.approx_tokens for c in corpus_chunks) <= 500


def test_chunk_ids_are_unique_and_stable_between_runs(corpus_chunks: list[Chunk]) -> None:
    again = chunk_documents(load_corpus(CORPUS_DIR))
    assert [c.chunk_id for c in again] == [c.chunk_id for c in corpus_chunks]
    assert again == corpus_chunks
    assert len({c.chunk_id for c in corpus_chunks}) == len(corpus_chunks)


# Ingestion ----------------------------------------------------------------------------------


def test_ingest_stores_every_chunk_and_the_embedding_metadata(tmp_path: Path) -> None:
    documents = load_corpus(CORPUS_DIR)
    store = ChromaVectorStore.open(tmp_path / "chroma", FakeEmbeddingProvider())
    report = ingest(documents, store)
    assert report.chunks == store.count()
    assert 80 <= report.chunks <= 120
    assert report.deleted == 0
    assert store.embedding_info() == {
        "embedding_provider": "fake",
        "embedding_model": "fake-hashing-v1",
        "dimension": 384,
    }
    hit = store.query("¿Cuánto cuesta el desayuno?", k=1)[0].chunk
    assert hit.doc_id in {d.doc_id for d in documents}
    assert hit.title and hit.section and hit.approx_tokens > 0
    assert "desayuno" in hit.text.lower()


def test_ingest_is_idempotent_and_removes_stale_chunks(tmp_path: Path) -> None:
    path = tmp_path / "chroma"
    documents = load_corpus(CORPUS_DIR)
    first = ingest(documents, ChromaVectorStore.open(path, FakeEmbeddingProvider()))
    store = ChromaVectorStore.open(path, FakeEmbeddingProvider())
    ids_before = store.ids()
    second = ingest(documents, store)
    assert second.chunks == first.chunks
    assert store.ids() == ids_before
    fewer = [d for d in documents if d.doc_id != "faq_general"]
    third = ingest(fewer, store)
    assert third.deleted == sum(1 for i in ids_before if i.startswith("faq_general#"))
    assert not any(i.startswith("faq_general#") for i in store.ids())


def test_cli_rebuild_with_the_fake_provider(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("EMBEDDING_PROVIDER", "fake")
    monkeypatch.setenv("CHROMA_PATH", str(tmp_path / "chroma"))
    assert main(["--rebuild", "--corpus", str(CORPUS_DIR)]) == 0
    assert main(["--rebuild", "--corpus", str(CORPUS_DIR)]) == 0
    output = capsys.readouterr().out
    assert "chunks" in output and "fake" in output
    store = ChromaVectorStore.open(tmp_path / "chroma", FakeEmbeddingProvider())
    assert 80 <= store.count() <= 120


def test_cli_if_empty_indexes_a_new_index_and_leaves_a_full_one_alone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """T8.3: the Compose ingest job runs on every start but only embeds the first time."""
    monkeypatch.setenv("EMBEDDING_PROVIDER", "fake")
    monkeypatch.setenv("CHROMA_PATH", str(tmp_path / "chroma"))
    assert main(["--if-empty", "--corpus", str(CORPUS_DIR)]) == 0
    assert "indexed" in capsys.readouterr().out
    store = ChromaVectorStore.open(tmp_path / "chroma", FakeEmbeddingProvider())
    chunks = store.count()
    assert chunks > 0

    empty_corpus = tmp_path / "empty"
    empty_corpus.mkdir()
    assert main(["--if-empty", "--corpus", str(empty_corpus)]) == 0
    assert f"already has {chunks} chunks" in capsys.readouterr().out
    assert store.count() == chunks


def test_cli_if_empty_and_rebuild_exclude_each_other() -> None:
    with pytest.raises(SystemExit):
        main(["--if-empty", "--rebuild"])


def test_cli_refuses_a_provider_change_without_rebuild(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "chroma"
    ChromaVectorStore.open(path, FakeEmbeddingProvider(dimension=64)).upsert([])
    monkeypatch.setenv("EMBEDDING_PROVIDER", "fake")
    monkeypatch.setenv("CHROMA_PATH", str(path))
    assert main(["--corpus", str(CORPUS_DIR)]) == 2
    assert "--rebuild" in capsys.readouterr().err


# Neighbourhood guide headings ---------------------------------------------------------------
# Guests ask "restaurants nearby" or "barrios cerca" in any language; a heading such as
# "Dónde comer" alone left the chunk below RAG_MIN_SCORE (manual test, 2026-12-10).

GUIDE_HEADINGS = {
    "guia_barrio_vigo#1": ("Barrios cerca del hotel", "Neighbourhoods near the hotel"),
    "guia_barrio_vigo#2": ("Barrios cerca del hotel", "Neighbourhoods near the hotel"),
    "guia_barrio_vigo#6": ("Restaurantes cerca del hotel", "Restaurants near the hotel"),
    "guia_barrio_vigo#7": ("Bares y cafés cerca del hotel", "Bars and cafés near the hotel"),
    "guia_barrio_vigo#8": ("Transporte", "Getting around"),
}


def _guide_chunks() -> list[Chunk]:
    documents = [d for d in load_corpus(CORPUS_DIR) if d.doc_id == "guia_barrio_vigo"]
    return chunk_documents(documents)


def test_every_section_of_the_neighbourhood_guide_has_a_bilingual_heading() -> None:
    for chunk in _guide_chunks():
        spanish, _, english = chunk.section.partition(" / ")
        assert spanish and english, f"{chunk.chunk_id} heading is not 'es / en': {chunk.section}"


@pytest.mark.parametrize(("chunk_id", "phrases"), GUIDE_HEADINGS.items())
def test_neighbourhood_guide_headings_name_what_guests_ask_for(
    chunk_id: str, phrases: tuple[str, str]
) -> None:
    chunk = next(c for c in _guide_chunks() if c.chunk_id == chunk_id)
    first_line = chunk.text.splitlines()[0]
    for phrase in phrases:
        assert phrase.lower() in first_line.lower(), f"{chunk_id}: {first_line!r} lacks {phrase!r}"
