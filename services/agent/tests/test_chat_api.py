"""T3.4: POST /chat with RAG, citations, the INSUFFICIENT rule, language, storage and traces.

The corpus is indexed with the fake embedder; the LLM is scripted and records every request,
so the tests check exactly what the model receives and what the API returns.
"""

import shutil
import sqlite3
from collections.abc import Callable, Iterator
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from agent.core.chat import ChatService, CostFunction
from agent.core.prompts import PromptManager
from agent.main import create_app
from agent.observability.cost import PricingTable
from agent.providers.base import (
    LLMError,
    LLMMessage,
    LLMRequest,
    LLMResponse,
    ReasoningBlock,
    TextBlock,
    Usage,
)
from agent.providers.embeddings import EmbeddingError, FakeEmbeddingProvider
from agent.rag.corpus import load_corpus
from agent.rag.ingest import ingest
from agent.rag.retriever import Retriever
from agent.rag.vector_store import ChromaVectorStore
from agent.settings import DEFAULT_PROMPTS_DIR, Settings
from agent.storage.db import ConversationStore

ROOT = Path(__file__).resolve().parents[3]
TODAY = date(2026, 12, 14)
PARKING_Q = "¿Cuánto cuesta dejar el coche en el garaje del hotel?"
PARKING_CHUNK_PREFIX = "parking_y_movilidad#"

Reply = Callable[[LLMRequest], LLMResponse]


class ScriptedLLM:
    """Answers with ``reply(request)`` and keeps every request it received."""

    name = "scripted"
    model_id = "scripted-model"

    def __init__(self, reply: Reply) -> None:
        self.reply = reply
        self.requests: list[LLMRequest] = []

    def generate(self, request: LLMRequest) -> LLMResponse:
        self.requests.append(request)
        return self.reply(request)


def _answer(text: str, *, stop: str = "end_turn", reasoning: bool = False) -> LLMResponse:
    content: list[ReasoningBlock | TextBlock] = [TextBlock(text=text)]
    if reasoning:
        content.insert(0, ReasoningBlock(text="", signature="sig"))
    return LLMResponse.model_validate(
        {
            "content": [block.model_dump() for block in content],
            "stop_reason": stop,
            "usage": Usage(input_tokens=1500, output_tokens=60),
            "latency_ms": 12,
            "model_id": "scripted-model",
        }
    )


def _cite_first_document(request: LLMRequest) -> LLMResponse:
    """Answer citing the first document of the turn, as a well-behaved model would."""
    turn = request.messages[-1].content[0]
    assert isinstance(turn, TextBlock)
    marker = '<document id="'
    if marker not in turn.text:
        return _answer("No tengo esa información. ¿Quieres que lo pase a recepción?")
    chunk_id = turn.text.split(marker, 1)[1].split('"', 1)[0]
    return _answer(f"Respuesta basada en el documento.\n[fuente: {chunk_id}]")


@pytest.fixture(scope="module")
def index(tmp_path_factory: pytest.TempPathFactory) -> ChromaVectorStore:
    store = ChromaVectorStore.open(
        tmp_path_factory.mktemp("chroma"), FakeEmbeddingProvider(), rebuild=True
    )
    ingest(load_corpus(ROOT / "data" / "corpus"), store)
    return store


@pytest.fixture
def make_client(
    index: ChromaVectorStore, tmp_path: Path
) -> Iterator[Callable[..., tuple[TestClient, ScriptedLLM, ChatService]]]:
    clients: list[TestClient] = []

    def make(
        reply: Reply = _cite_first_document,
        *,
        min_score: float = 0.05,
        top_k: int = 5,
        debug: bool = True,
        max_turns: int = 30,
        prompts: PromptManager | None = None,
        cost: CostFunction | None = None,
    ) -> tuple[TestClient, ScriptedLLM, ChatService]:
        llm = ScriptedLLM(reply)
        service = ChatService(
            retriever=Retriever(index, top_k=top_k, min_score=min_score),
            llm=llm,
            prompts=prompts or PromptManager(DEFAULT_PROMPTS_DIR),
            store=ConversationStore(tmp_path / "agent.db"),
            hotel_name="Hotel Atlántico Vigo",
            today=lambda: TODAY,
            max_turns=max_turns,
            cost=cost,
        )
        client = TestClient(create_app(Settings(debug_trace=debug), service))
        client.__enter__()
        clients.append(client)
        return client, llm, service

    yield make
    for client in clients:
        client.__exit__(None, None, None)


# --- Answers with citations ------------------------------------------------------------------


def test_answer_in_spanish_with_a_valid_citation(make_client: Callable[..., tuple]) -> None:
    client, llm, _ = make_client()
    response = client.post("/chat", json={"message": PARKING_Q})

    assert response.status_code == 200
    body = response.json()
    assert body["conversation_id"].startswith("c_")
    assert body["turn"] == 1
    assert body["language"] == "es"
    assert body["handoff"] == {"created": False, "ticket_id": None}
    assert body["needs_clarification"] is False
    assert len(body["citations"]) == 1
    citation = body["citations"][0]
    assert citation["chunk_id"].startswith(PARKING_CHUNK_PREFIX)
    assert citation["title"] == "Aparcamiento y movilidad"
    assert citation["snippet"]
    assert f"[fuente: {citation['chunk_id']}]" in body["reply"]

    sent = llm.requests[0]
    assert sent.temperature is None  # Q-012
    assert "Hotel Atlántico Vigo" in sent.system
    assert "2026-12-14" in sent.system
    turn = sent.messages[-1].content[0]
    assert isinstance(turn, TextBlock)
    assert "context_status: OK" in turn.text
    assert "language: es (Spanish)" in turn.text


def test_galician_question_is_answered_in_galician(make_client: Callable[..., tuple]) -> None:
    client, llm, _ = make_client()
    body = client.post(
        "/chat", json={"message": "Bos días, ten garaxe o hotel? Canto custa?"}
    ).json()
    assert body["language"] == "gl"
    turn = llm.requests[0].messages[-1].content[0]
    assert isinstance(turn, TextBlock)
    assert "language: gl (Galician)" in turn.text


def test_invented_citation_is_removed_and_flagged(make_client: Callable[..., tuple]) -> None:
    def invent(request: LLMRequest) -> LLMResponse:
        return _answer("Hay spa.\n[fuente: spa_inventado#7]")

    client, _, service = make_client(invent)
    body = client.post("/chat", json={"message": PARKING_Q}).json()
    assert "spa_inventado#7" not in body["reply"]
    assert body["citations"] == []
    assert "guardrail.invalid_citation" in body["debug"]["flags"]
    trace = service.store.traces(body["conversation_id"])[0]
    assert trace["invalid_citations"] == ["spa_inventado#7"]


# --- INSUFFICIENT ------------------------------------------------------------------------------


def test_out_of_corpus_question_takes_the_insufficient_path(
    make_client: Callable[..., tuple],
) -> None:
    client, llm, service = make_client(min_score=0.99)
    body = client.post("/chat", json={"message": "¿Cuál es la capital de Mongolia?"}).json()

    turn = llm.requests[0].messages[-1].content[0]
    assert isinstance(turn, TextBlock)
    assert "context_status: INSUFFICIENT" in turn.text
    assert "<document " not in turn.text
    assert body["citations"] == []
    assert body["debug"]["context_status"] == "INSUFFICIENT"
    assert body["debug"]["retrieval"] == []
    assert "recepción" in body["reply"]
    trace = service.store.traces(body["conversation_id"])[0]
    assert trace["retrieval"]["context_status"] == "INSUFFICIENT"
    assert all(not chunk["used"] for chunk in trace["retrieval"]["chunks"])


# --- Conversation and history ---------------------------------------------------------------


def test_follow_up_appends_to_the_history_and_reuses_the_system_prompt(
    make_client: Callable[..., tuple], tmp_path: Path
) -> None:
    prompts_dir = tmp_path / "prompts"
    shutil.copytree(DEFAULT_PROMPTS_DIR, prompts_dir)
    client, llm, service = make_client(prompts=PromptManager(prompts_dir))

    first = client.post("/chat", json={"message": "¿Admitís perros en el hotel?"}).json()
    # A new prompt version (v2, with another system prompt) is activated between the turns.
    (prompts_dir / "active.yaml").write_text("prompt_version: v2\n", encoding="utf-8")
    second = client.post(
        "/chat", json={"conversation_id": first["conversation_id"], "message": "¿y con gato?"}
    ).json()

    assert second["turn"] == 2
    first_request, second_request = llm.requests
    assert second_request.system == first_request.system
    # Append-only: the first two messages are exactly those of turn 1.
    assert second_request.messages[0] == first_request.messages[0]
    assert second_request.messages[1].role == "assistant"
    assert len(second_request.messages) == 3
    trace = service.store.traces(first["conversation_id"])[1]
    assert trace["retrieval"]["query"] == "¿Admitís perros en el hotel?\n¿y con gato?"
    assert trace["prompt_version"] == "v1"  # the conversation keeps its version


def test_a_change_of_topic_retrieves_the_new_topic(make_client: Callable[..., tuple]) -> None:
    """Q-039: the earlier turns of the query must not drown the guest's new question."""
    client, llm, service = make_client(top_k=2)
    first = client.post(
        "/chat", json={"message": "¿Cuánto cuesta el parking del garaje por noche?"}
    ).json()
    conversation = {"conversation_id": first["conversation_id"]}
    for message in (
        "¿Tenéis cargador para coche eléctrico en el garaje?",
        "¿Hay algún restaurante cerca del hotel?",
    ):
        client.post("/chat", json={**conversation, "message": message})

    turn = llm.requests[-1].messages[-1].content[0]
    assert isinstance(turn, TextBlock)
    assert '<document id="guia_barrio_vigo#6"' in turn.text
    trace = service.store.traces(first["conversation_id"])[2]
    assert "guia_barrio_vigo#6" in [chunk["chunk_id"] for chunk in trace["retrieval"]["chunks"]]
    assert trace["retrieval"]["message_query"] == "¿Hay algún restaurante cerca del hotel?"


def test_reasoning_blocks_are_stored_unchanged(make_client: Callable[..., tuple]) -> None:
    def think(request: LLMRequest) -> LLMResponse:
        return _answer("Hola. [fuente: inventada#1]", reasoning=True)

    client, _, service = make_client(think)
    first = client.post("/chat", json={"message": "Hola, buenos días a todos"}).json()
    history = service.store.messages(first["conversation_id"])
    assert history[1] == LLMMessage(
        role="assistant",
        content=[
            ReasoningBlock(text="", signature="sig"),
            TextBlock(text="Hola. [fuente: inventada#1]"),
        ],
    )


def test_unknown_conversation_is_404(make_client: Callable[..., tuple]) -> None:
    client, _, _ = make_client()
    response = client.post("/chat", json={"conversation_id": "c_missing", "message": "Hola"})
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "conversation_not_found"


def test_turn_limit(make_client: Callable[..., tuple]) -> None:
    client, _, _ = make_client(max_turns=2)
    conversation_id = client.post("/chat", json={"message": "Hola"}).json()["conversation_id"]
    payload = {"conversation_id": conversation_id, "message": "Hola"}
    assert client.post("/chat", json=payload).status_code == 200
    response = client.post("/chat", json=payload)
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "turn_limit_reached"


@pytest.mark.parametrize("message", ["", "   ", "x" * 1001])
def test_invalid_messages_are_rejected(make_client: Callable[..., tuple], message: str) -> None:
    client, llm, _ = make_client()
    response = client.post("/chat", json={"message": message})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"
    assert llm.requests == []


# --- Failures of the model ---------------------------------------------------------------------


def test_provider_error_answers_with_the_template(make_client: Callable[..., tuple]) -> None:
    def fail(request: LLMRequest) -> LLMResponse:
        raise LLMError("Bedrock ThrottlingException after 3 attempts", provider="bedrock")

    client, _, service = make_client(fail)
    body = client.post("/chat", json={"message": "What time is breakfast served?"}).json()
    assert body["language"] == "en"
    assert "reception" in body["reply"]
    assert "llm_error" in body["debug"]["flags"]
    assert service.store.messages(body["conversation_id"]) == []
    assert "ThrottlingException" in service.store.traces(body["conversation_id"])[0]["error"]


def test_refusal_answers_with_the_template(make_client: Callable[..., tuple]) -> None:
    client, _, _ = make_client(lambda request: _answer("", stop="refusal"))
    body = client.post("/chat", json={"message": "¿A qué hora es el desayuno?"}).json()
    assert "recepción" in body["reply"]
    assert "llm_refusal" in body["debug"]["flags"]


# --- Traces, debug and service endpoints ----------------------------------------------------


def test_trace_has_chunks_scores_and_prompt_version(make_client: Callable[..., tuple]) -> None:
    client, _, service = make_client()
    body = client.post("/chat", json={"message": PARKING_Q}).json()
    (trace,) = service.store.traces(body["conversation_id"])
    assert trace["trace_id"] == body["debug"]["trace_id"]
    assert trace["prompt_version"] == "v1"
    assert trace["message"] == PARKING_Q
    chunks = trace["retrieval"]["chunks"]
    assert len(chunks) == 5
    assert all(isinstance(chunk["score"], float) for chunk in chunks)
    assert chunks[0]["chunk_id"].startswith(PARKING_CHUNK_PREFIX)
    assert trace["tokens_in"] == 1500
    assert trace["tokens_out"] == 60
    assert trace["model_id"] == "scripted-model"
    assert trace["language"]["value"] == "es"
    assert trace["citations"] == [body["citations"][0]["chunk_id"]]
    assert body["debug"]["prompt_version"] == "v1"
    assert body["debug"]["retrieval"][0]["chunk_id"] == chunks[0]["chunk_id"]


def test_debug_is_hidden_unless_debug_trace(make_client: Callable[..., tuple]) -> None:
    client, _, _ = make_client(debug=False)
    body = client.post("/chat", json={"message": PARKING_Q}).json()
    assert "debug" not in body


def test_health_and_config(make_client: Callable[..., tuple]) -> None:
    client, _, _ = make_client()
    assert client.get("/health").json() == {"status": "ok"}
    config = client.get("/config").json()
    assert config["prompt_version"] == "v1"
    assert config["model_id"] == "scripted-model"
    assert config["rag_top_k"] == 5
    assert not any("key" in name for name in config)


def test_turn_cost_is_in_the_trace_and_in_debug(
    make_client: Callable[..., tuple], tmp_path: Path
) -> None:
    """T3.5 with fictitious prices: 1,500 x 2 / 1M + 60 x 10 / 1M = 0.0036 USD."""
    pricing = tmp_path / "pricing.yaml"
    pricing.write_text(
        "checked_on: 2026-01-01\nmodels:\n  scripted-model:\n"
        "    input_per_million: 2.0\n    output_per_million: 10.0\n",
        encoding="utf-8",
    )
    client, _, service = make_client(cost=PricingTable.load(pricing).cost)
    body = client.post("/chat", json={"message": PARKING_Q}).json()
    assert body["debug"]["cost_usd"] == pytest.approx(0.0036)
    (trace,) = service.store.traces(body["conversation_id"])
    assert trace["cost_usd"] == pytest.approx(0.0036)


def test_failed_turn_has_no_cost(make_client: Callable[..., tuple], tmp_path: Path) -> None:
    def fail(request: LLMRequest) -> LLMResponse:
        raise LLMError("boom", provider="scripted")

    client, _, _ = make_client(fail, cost=lambda model_id, usage: 1.0)
    assert client.post("/chat", json={"message": PARKING_Q}).json()["debug"]["cost_usd"] is None


def test_embedding_failure_answers_with_the_template(
    make_client: Callable[..., tuple], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Q-022: a provider failure in retrieval is a 200 with the template, not a 500."""
    client, llm, service = make_client()

    def broken(*args: object, **kwargs: object) -> None:
        raise EmbeddingError("Bedrock embedding failed: ValidationException")

    monkeypatch.setattr(service.retriever, "retrieve", broken)
    response = client.post("/chat", json={"message": PARKING_Q})
    assert response.status_code == 200
    body = response.json()
    assert "recepción" in body["reply"]
    assert "retrieval_error" in body["debug"]["flags"]
    assert llm.requests == []
    (trace,) = service.store.traces(body["conversation_id"])
    assert "ValidationException" in trace["error"]


def test_concurrent_turn_is_a_409(
    make_client: Callable[..., tuple], monkeypatch: pytest.MonkeyPatch
) -> None:
    client, _, service = make_client()

    def clash(*args: object, **kwargs: object) -> None:
        raise sqlite3.IntegrityError("UNIQUE constraint failed: turns.conversation_id, turns.turn")

    monkeypatch.setattr(service.store, "save_turn", clash)
    response = client.post("/chat", json={"message": PARKING_Q})
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "concurrent_turn"
