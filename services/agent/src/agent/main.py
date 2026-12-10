"""FastAPI app of the agent: ``uvicorn agent.main:app --port 8000`` (docs/spec.md 7.2).

Settings come from the environment (load .env with ``uv run --env-file .env``). The index must
exist (``make ingest``) with the same embedding provider.
"""

import secrets
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Annotated

import httpx
from fastapi import Depends, FastAPI, Header, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse

import agent
from agent.api.schemas import (
    ChatRequest,
    ChatResponse,
    CitationOut,
    ConfigResponse,
    DebugOut,
    ErrorBody,
    ErrorResponse,
    HandoffOut,
    HealthResponse,
    RetrievalOut,
    ToolCallOut,
    TracesResponse,
)
from agent.core.chat import ChatError, ChatService, ConversationNotFoundError
from agent.core.prompts import PromptManager, hotel_name_from_facts, public_contacts_from_facts
from agent.observability.cost import PricingTable
from agent.providers.factory import get_embedding_provider, get_llm_provider
from agent.rag.retriever import Retriever
from agent.rag.vector_store import ChromaVectorStore
from agent.reports.daily import DailySummary, DailySummaryService
from agent.settings import ConfigurationError, Settings
from agent.storage.db import ConversationStore
from agent.storage.outbox import HandoffStore
from agent.tools.bookings_client import BookingsClient
from agent.tools.handoff import HandoffService, HandoffWebhook, OutboxWorker
from agent.tools.registry import build_registry

STATIC_DIR = Path(__file__).resolve().parents[2] / "static"
"""services/agent/static: the demo page (spec 5.6)."""


@dataclass
class AppState:
    settings: Settings
    service: ChatService
    outbox: OutboxWorker | None = None


def build_service(
    settings: Settings,
    *,
    bookings_http: httpx.Client | None = None,
    webhook_http: httpx.Client | None = None,
) -> tuple[ChatService, OutboxWorker]:
    """Wire the real components from settings (index, providers, prompts, tools, database).

    ``bookings_http`` and ``webhook_http`` replace the HTTP clients of the bookings API and the
    n8n webhook (``scripts/manual_conversations.py`` serves both in process).
    """
    store = ChromaVectorStore.open(
        settings.chroma_path,
        get_embedding_provider(settings),
        collection=settings.chroma_collection,
    )
    if not settings.bookings_api_key:
        raise ConfigurationError("BOOKINGS_API_KEY is required: the agent tools call the API")
    if not settings.handoff_webhook_secret:
        raise ConfigurationError("HANDOFF_WEBHOOK_SECRET is required: handoffs call the webhook")
    bookings = BookingsClient(
        settings.bookings_base_url,
        settings.bookings_api_key,
        timeout=settings.bookings_timeout_s,
        http=bookings_http,
    )
    handoffs = HandoffService(
        HandoffStore(settings.agent_db_path),
        HandoffWebhook(settings.n8n_base_url, settings.handoff_webhook_secret, http=webhook_http),
        agent_base_url=settings.agent_base_url,
    )
    service = ChatService(
        retriever=Retriever.from_settings(store, settings),
        llm=get_llm_provider(settings),
        prompts=PromptManager(settings.prompts_dir, settings.prompt_version),
        store=ConversationStore(settings.agent_db_path),
        hotel_name=hotel_name_from_facts(settings.facts_path),
        today=settings.today,
        cost=PricingTable.load(settings.pricing_path).cost,
        tools=build_registry(bookings, extra_tools=[handoffs.tool()]),
        handoffs=handoffs,
        public_contacts=public_contacts_from_facts(settings.facts_path),
    )
    return service, OutboxWorker(handoffs, settings.outbox_interval_s)


def _error(status_code: int, code: str, message: str, details: dict[str, object]) -> JSONResponse:
    body = ErrorResponse(error=ErrorBody(code=code, message=message, details=details))
    return JSONResponse(status_code=status_code, content=body.model_dump(mode="json"))


class InternalAuthError(Exception):
    def __init__(self, status_code: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message


def require_internal_key(
    request: Request, x_internal_key: Annotated[str | None, Header()] = None
) -> None:
    """``X-Internal-Key`` of the /internal endpoints (spec 7.2), compared in constant time."""
    expected = request.app.state.agent.settings.internal_api_key
    if not expected:
        raise InternalAuthError(503, "internal_disabled", "INTERNAL_API_KEY is not configured")
    if not x_internal_key or not secrets.compare_digest(x_internal_key, expected):
        raise InternalAuthError(401, "unauthorized", "missing or wrong X-Internal-Key")


def create_app(settings: Settings | None = None, service: ChatService | None = None) -> FastAPI:
    """The app; tests pass ``settings`` and a ready ``service`` with fake components."""

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        resolved = settings or Settings.from_env()
        if service is not None:
            app.state.agent = AppState(resolved, service)
        else:
            built, outbox = build_service(resolved)
            app.state.agent = AppState(resolved, built, outbox)
            outbox.start()
        try:
            yield
        finally:
            if app.state.agent.outbox is not None:
                app.state.agent.outbox.stop()

    app = FastAPI(title="Atlantico Concierge agent", version=agent.__version__, lifespan=lifespan)

    @app.exception_handler(ChatError)
    async def chat_error(request: Request, error: ChatError) -> JSONResponse:
        return _error(error.status_code, error.code, error.message, error.details)

    @app.exception_handler(InternalAuthError)
    async def internal_auth_error(request: Request, error: InternalAuthError) -> JSONResponse:
        return _error(error.status_code, error.code, error.message, {})

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, error: RequestValidationError) -> JSONResponse:
        problems = [
            {"field": ".".join(str(part) for part in item["loc"][1:]), "message": item["msg"]}
            for item in error.errors()
        ]
        return _error(422, "validation_error", "invalid request body", {"errors": problems})

    @app.post(
        "/chat",
        response_model=ChatResponse,
        responses={404: {"model": ErrorResponse}, 409: {"model": ErrorResponse}},
    )
    def chat(body: ChatRequest, request: Request) -> JSONResponse:
        state: AppState = request.app.state.agent
        result = state.service.handle(body.message, body.conversation_id, body.client_lang_hint)
        response = ChatResponse(
            conversation_id=result.conversation_id,
            turn=result.turn,
            reply=result.reply,
            language=result.language,
            citations=[CitationOut(**c.model_dump()) for c in result.citations],
            handoff=HandoffOut(
                created=result.handoff_ticket is not None, ticket_id=result.handoff_ticket
            ),
            needs_clarification=False,
            debug=DebugOut(
                trace_id=result.trace_id,
                prompt_version=result.prompt_version,
                tools_called=result.tools_called,
                tools=[ToolCallOut(**call) for call in result.tool_calls],
                retrieval=[
                    RetrievalOut(chunk_id=r.chunk_id, score=r.score) for r in result.retrieval
                ],
                context_status=result.context_status,
                flags=result.flags,
                tokens_in=result.tokens_in,
                tokens_out=result.tokens_out,
                cost_usd=result.cost_usd,
                latency_ms=result.latency_ms,
            ),
        )
        content = response.model_dump(mode="json")
        if not state.settings.debug_trace:
            content.pop("debug")
        return JSONResponse(content=content)

    @app.get(
        "/internal/summary/daily",
        response_model=DailySummary,
        dependencies=[Depends(require_internal_key)],
        responses={401: {"model": ErrorResponse}, 503: {"model": ErrorResponse}},
    )
    def daily_summary(
        request: Request,
        day: Annotated[date, Query(alias="date", description="Day to summarize, YYYY-MM-DD")],
    ) -> DailySummary:
        """Statistics and narrative of one day for the manager (spec 9.2)."""
        state: AppState = request.app.state.agent
        summaries = DailySummaryService(
            state.service.store.path, state.service.llm, state.service.prompts
        )
        return summaries.summarize(day)

    @app.get(
        "/internal/traces/{conversation_id}",
        response_model=TracesResponse,
        dependencies=[Depends(require_internal_key)],
        responses={
            401: {"model": ErrorResponse},
            404: {"model": ErrorResponse},
            503: {"model": ErrorResponse},
        },
    )
    def traces(conversation_id: str, request: Request) -> TracesResponse:
        """The stored traces of one conversation, one per turn (spec 5.8)."""
        store = request.app.state.agent.service.store
        if store.get_conversation(conversation_id) is None:
            raise ConversationNotFoundError(f"conversation {conversation_id} does not exist")
        return TracesResponse(conversation_id=conversation_id, traces=store.traces(conversation_id))

    @app.get("/", include_in_schema=False)
    def demo_page() -> FileResponse:
        """The demo web page: one self-contained file, no external resources."""
        return FileResponse(STATIC_DIR / "index.html", media_type="text/html; charset=utf-8")

    @app.get("/health", response_model=HealthResponse)
    def health() -> HealthResponse:
        return HealthResponse()

    @app.get("/config", response_model=ConfigResponse)
    def config(request: Request) -> ConfigResponse:
        state: AppState = request.app.state.agent
        current = state.settings
        return ConfigResponse(
            version=agent.__version__,
            llm_provider=current.llm_provider,
            model_id=state.service.llm.model_id,
            embedding_provider=current.embedding_provider,
            prompt_version=state.service.prompts.active_version(),
            rag_top_k=state.service.retriever.top_k,
            rag_min_score=state.service.retriever.min_score,
            debug_trace=current.debug_trace,
        )

    return app


app = create_app()
