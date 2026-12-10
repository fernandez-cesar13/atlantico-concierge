"""Shared fixtures of the agent tests: a small index and the real bookings API in memory."""

from collections.abc import Callable, Iterator
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from agent.core.chat import ChatService
from agent.core.prompts import PromptManager
from agent.providers.embeddings import FakeEmbeddingProvider
from agent.providers.fake import ScriptedProvider, ScriptStep
from agent.rag.corpus import load_corpus
from agent.rag.ingest import ingest
from agent.rag.retriever import Retriever
from agent.rag.vector_store import ChromaVectorStore
from agent.settings import DEFAULT_PROMPTS_DIR
from agent.storage.db import ConversationStore
from agent.tools.bookings_client import BookingsClient
from agent.tools.handoff import Handoffs
from agent.tools.registry import Tool, build_registry
from bookings.main import create_app as create_bookings_app
from bookings.settings import Clock
from bookings.settings import Settings as BookingsSettings

ROOT = Path(__file__).resolve().parents[3]
TODAY = date(2026, 12, 14)
BOOKINGS_KEY = "test-bookings-key"


@pytest.fixture(scope="session")
def agent_index(tmp_path_factory: pytest.TempPathFactory) -> ChromaVectorStore:
    store = ChromaVectorStore.open(
        tmp_path_factory.mktemp("agent_chroma"), FakeEmbeddingProvider(), rebuild=True
    )
    ingest(load_corpus(ROOT / "data" / "corpus"), store)
    return store


@pytest.fixture
def bookings_http(tmp_path: Path) -> Iterator[TestClient]:
    """The simulated bookings API (seeded, FIXED_TODAY 2026-12-14) served in memory."""
    app = create_bookings_app(
        BookingsSettings(
            api_key=BOOKINGS_KEY,
            db_path=tmp_path / "bookings.sqlite3",
            env="dev",
            clock=Clock(TODAY),
        )
    )
    with TestClient(app) as client:
        yield client


@pytest.fixture
def bookings_client(bookings_http: TestClient) -> BookingsClient:
    return BookingsClient("http://testserver", BOOKINGS_KEY, http=bookings_http)


MakeService = Callable[..., tuple[ChatService, ScriptedProvider]]


@pytest.fixture
def make_service(
    agent_index: ChromaVectorStore, bookings_client: BookingsClient, tmp_path: Path
) -> MakeService:
    """A ChatService with the scripted FakeProvider, real tools and an optional handoff."""

    def make(
        script: list[ScriptStep],
        *,
        handoffs: Handoffs | None = None,
        extra_tools: list[Tool] | None = None,
        **options: Any,
    ) -> tuple[ChatService, ScriptedProvider]:
        llm = ScriptedProvider(script)
        service = ChatService(
            retriever=Retriever(agent_index, top_k=5, min_score=0.05),
            llm=llm,
            prompts=PromptManager(DEFAULT_PROMPTS_DIR),
            store=ConversationStore(tmp_path / "agent.db"),
            hotel_name="Hotel Atlántico Vigo",
            today=lambda: TODAY,
            tools=build_registry(bookings_client, extra_tools=extra_tools),
            handoffs=handoffs,
            **options,
        )
        return service, llm

    return make
