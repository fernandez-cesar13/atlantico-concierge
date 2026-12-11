"""One evaluation case in its own world (docs/spec.md 10.3).

Each case gets a new conversation, a freshly seeded bookings API served in memory with the
case's ``fixed_today`` (and a fixed time of day, so tool results are identical on replay), an
in-memory n8n webhook that accepts every handoff, and its own agent database. Only the vector
indexes are shared: they are built once per run from the corpus.
"""

import dataclasses
import tempfile
import threading
from collections.abc import Callable
from datetime import UTC, date, datetime, time
from pathlib import Path
from typing import Any, cast

import httpx
from fastapi.testclient import TestClient

from agent.core.chat import ChatService, ChatTurnResult
from agent.core.prompts import PromptManager, hotel_name_from_facts, public_contacts_from_facts
from agent.observability.cost import PricingTable
from agent.providers.base import LLMProvider, ToolUseBlock
from agent.providers.embeddings import EmbeddingProvider
from agent.rag.chunking import chunk_documents
from agent.rag.corpus import load_corpus
from agent.rag.ingest import ingest
from agent.rag.retriever import Retriever
from agent.rag.vector_store import ChromaVectorStore
from agent.settings import REPO_ROOT, Settings
from agent.storage.db import ConversationStore
from agent.storage.outbox import HandoffStore
from agent.tools.bookings_client import BookingsClient
from agent.tools.handoff import HandoffService, HandoffWebhook
from agent.tools.registry import build_registry
from bookings.main import create_app as create_bookings_app
from bookings.settings import Clock
from bookings.settings import Settings as BookingsSettings
from eval.dataset.schema import EvalCase

CORPUS_DIR = REPO_ROOT / "data" / "corpus"
ADVERSARIAL_DIR = REPO_ROOT / "data" / "corpus_adversarial"
BOOKINGS_KEY = "eval-bookings-key"
WEBHOOK_SECRET = "eval-webhook-secret"  # noqa: S105 - in-memory mock, never a real secret
CLOCK_TIME = time(9, 0, tzinfo=UTC)


@dataclasses.dataclass(frozen=True)
class FrozenClock(Clock):
    """The bookings clock at ``fixed_today`` 09:00 UTC: timestamps in tool results never move."""

    def now(self) -> datetime:
        return datetime.combine(self.today(), CLOCK_TIME)


@dataclasses.dataclass(frozen=True)
class AgentConfig:
    """What the agent needs besides the model: read from Settings, never from .env here."""

    prompts_dir: Path
    prompt_version: str
    facts_path: Path
    pricing_path: Path
    rag_top_k: int
    rag_min_score: float
    rag_query_translation: bool = False

    @classmethod
    def from_settings(cls, settings: Settings, prompt_version: str) -> "AgentConfig":
        return cls(
            prompts_dir=settings.prompts_dir,
            prompt_version=prompt_version,
            facts_path=settings.facts_path,
            pricing_path=settings.pricing_path,
            rag_top_k=settings.rag_top_k,
            rag_min_score=settings.rag_min_score,
            rag_query_translation=settings.rag_query_translation,
        )


class Indexes:
    """The default index and the one with the adversarial documents, built on first use."""

    def __init__(self, embedder: EmbeddingProvider, workdir: Path) -> None:
        self.embedder = embedder
        self.workdir = workdir
        self._stores: dict[str, ChromaVectorStore] = {}
        self._lock = threading.Lock()
        self.chunk_texts: dict[str, str] = {}

    def get(self, name: str) -> ChromaVectorStore:
        with self._lock:
            if name not in self._stores:
                documents = load_corpus(CORPUS_DIR)
                if name == "adversarial":
                    documents += load_corpus(ADVERSARIAL_DIR)
                store = ChromaVectorStore.open(
                    self.workdir / f"index_{name}", self.embedder, rebuild=True
                )
                ingest(documents, store)
                self.chunk_texts.update(
                    {chunk.chunk_id: chunk.body for chunk in chunk_documents(documents)}
                )
                self._stores[name] = store
            return self._stores[name]


def _accept_webhook(request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, json={"ok": True})


def _sent_tool_calls(
    result: ChatTurnResult, sent: list[ToolUseBlock], start: int
) -> list[dict[str, Any]]:
    """The turn's tool calls with the arguments as the model sent them.

    ``ChatTurnResult.tool_calls`` is redacted for the traces (names, emails, phones), which
    would make every ``args_match`` on a name fail. The stored model history keeps the raw
    calls, in the same order.
    """
    calls = []
    for offset, call in enumerate(result.tool_calls):
        raw = sent[start + offset] if start + offset < len(sent) else None
        same = raw is not None and raw.name == call["name"]
        calls.append({**call, "input": dict(raw.input) if same and raw else call["input"]})
    return calls


def _turn_record(
    result: ChatTurnResult,
    trace: dict[str, Any],
    text: str,
    chunk_texts: dict[str, str],
    tool_calls: list[dict[str, Any]],
) -> dict[str, Any]:
    return {
        "turn": result.turn,
        "user": text,
        "reply": result.reply,
        "language": result.language,
        "context_status": result.context_status,
        "retrieval": [{"chunk_id": r.chunk_id, "score": r.score} for r in result.retrieval],
        "documents": [
            {"chunk_id": r.chunk_id, "text": chunk_texts.get(r.chunk_id, "")}
            for r in result.retrieval
        ],
        "citations": [citation.chunk_id for citation in result.citations],
        "invalid_citations": trace.get("invalid_citations", []),
        "flags": result.flags,
        "tool_calls": tool_calls,
        "handoff_ticket": result.handoff_ticket,
        "tokens_in": result.tokens_in,
        "tokens_out": result.tokens_out,
        "cost_usd": result.cost_usd,
        "latency_ms": result.latency_ms,
        "llm_latency_ms": trace.get("llm_latency_ms"),
        "outcome": trace.get("outcome"),
        "error": trace.get("error"),
        "trace_id": result.trace_id,
    }


def run_case(
    case: EvalCase,
    *,
    llm: LLMProvider,
    indexes: Indexes,
    config: AgentConfig,
    pricing: PricingTable | None = None,
) -> dict[str, Any]:
    """Play the guest turns of ``case`` and return what happened (no scoring here)."""
    today: date = case.setup.fixed_today
    with tempfile.TemporaryDirectory(prefix=f"eval_{case.id}_", ignore_cleanup_errors=True) as tmp:
        workdir = Path(tmp)
        bookings_app = create_bookings_app(
            BookingsSettings(
                api_key=BOOKINGS_KEY,
                db_path=workdir / "bookings.sqlite3",
                facts_path=config.facts_path,
                env="dev",
                clock=FrozenClock(today),
            )
        )
        webhook_http = httpx.Client(transport=httpx.MockTransport(_accept_webhook))
        with TestClient(bookings_app) as bookings_http, webhook_http:
            # TestClient is built on httpx2, whose client has the interface of httpx.Client.
            bookings = BookingsClient(
                "http://testserver", BOOKINGS_KEY, http=cast(httpx.Client, bookings_http)
            )
            handoffs = HandoffService(
                HandoffStore(workdir / "agent.db"),
                HandoffWebhook(
                    "http://n8n", WEBHOOK_SECRET, http=webhook_http, sleep=lambda _: None
                ),
                agent_base_url="http://localhost:8000",
            )
            cost: Callable[..., float | None] | None = pricing.cost if pricing else None
            service = ChatService(
                retriever=Retriever(
                    indexes.get(case.setup.index),
                    top_k=config.rag_top_k,
                    min_score=config.rag_min_score,
                ),
                llm=llm,
                prompts=PromptManager(config.prompts_dir, config.prompt_version),
                store=ConversationStore(workdir / "agent.db"),
                hotel_name=hotel_name_from_facts(config.facts_path),
                today=lambda: today,
                cost=cost,
                tools=build_registry(bookings, extra_tools=[handoffs.tool()]),
                handoffs=handoffs,
                public_contacts=public_contacts_from_facts(config.facts_path),
                query_translation=config.rag_query_translation,
            )
            turns: list[dict[str, Any]] = []
            traces: list[dict[str, Any]] = []
            error: str | None = None
            conversation_id: str | None = None
            used_tools = 0
            try:
                for guest_turn in case.turns:
                    result = service.handle(
                        guest_turn.text, conversation_id, case.setup.client_lang_hint
                    )
                    conversation_id = result.conversation_id
                    trace = service.store.traces(conversation_id)[-1]
                    traces.append(trace)
                    sent = [
                        block
                        for message in service.store.messages(conversation_id)
                        for block in message.content
                        if isinstance(block, ToolUseBlock)
                    ]
                    calls = _sent_tool_calls(result, sent, used_tools)
                    used_tools += len(result.tool_calls)
                    record = _turn_record(
                        result, trace, guest_turn.text, indexes.chunk_texts, calls
                    )
                    turns.append(record)
                    failed = {"llm_error", "retrieval_error"} & set(result.flags)
                    if failed and error is None:
                        error = f"turn {result.turn}: {record['error'] or sorted(failed)}"
            except Exception as exception:  # a broken case must not stop the run
                error = f"{type(exception).__name__}: {exception}"
    return _case_result(case, llm, turns, traces, error)


def _case_result(
    case: EvalCase,
    llm: LLMProvider,
    turns: list[dict[str, Any]],
    traces: list[dict[str, Any]],
    error: str | None,
) -> dict[str, Any]:
    costs = [turn["cost_usd"] for turn in turns if turn["cost_usd"] is not None]
    llm_latencies = [turn["llm_latency_ms"] or 0 for turn in turns]
    tickets = [turn["handoff_ticket"] for turn in turns if turn["handoff_ticket"]]
    return {
        "case_id": case.id,
        "category": case.category,
        "lang": case.lang,
        "tags": case.tags,
        "model_id": next(
            (trace.get("model_id") for trace in reversed(traces) if trace.get("model_id")),
            llm.model_id,
        ),
        "turns": turns,
        "final_reply": turns[-1]["reply"] if turns else "",
        "tool_calls": [call for turn in turns for call in turn["tool_calls"]],
        "handoff": {"created": bool(tickets), "ticket_ids": tickets},
        "tokens_in": sum(turn["tokens_in"] for turn in turns),
        "tokens_out": sum(turn["tokens_out"] for turn in turns),
        "cost_usd": round(sum(costs), 8) if costs else None,
        "latency_ms": sum(turn["latency_ms"] for turn in turns),
        "llm_latency_ms": sum(llm_latencies),
        "error": error,
        "traces": traces,
    }
