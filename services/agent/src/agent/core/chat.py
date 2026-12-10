"""One chat turn with RAG and no tools yet (docs/spec.md 4.2, 5.2 and T3.4).

1. Load the conversation, or create it and render its system prompt once (Q-021).
2. Detect the language of the message (Q-009).
3. Retrieve with the contextual query; below ``min_score`` the context is ``INSUFFICIENT``.
4. Append the new user turn to the history and call the model (history only grows, Q-012).
5. Check the citations, fall back to the "I don't know" template on a refusal or an error.
6. Store the turn and its trace.
"""

import logging
import secrets
import sqlite3
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from typing import Any, Literal

from agent.core.citations import Citation, check_citations
from agent.core.history import build_user_turn, retrieval_query
from agent.core.language import detect_language
from agent.core.prompts import PromptManager
from agent.providers.base import (
    LLMError,
    LLMMessage,
    LLMProvider,
    LLMRequest,
    LLMResponse,
    TextBlock,
    Usage,
)
from agent.providers.embeddings import EmbeddingError
from agent.rag.retriever import RetrievalResult, Retriever
from agent.storage.db import Conversation, ConversationStore, Turn

logger = logging.getLogger("agent.chat")

MAX_TURNS = 30
MAX_TOKENS = 700

CostFunction = Callable[[str, Usage], float | None]
ContextStatus = Literal["OK", "INSUFFICIENT"]


class ChatError(Exception):
    """A request the chat cannot serve; ``code`` and ``status_code`` go to the API."""

    code = "chat_error"
    status_code = 400

    def __init__(self, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.details = details or {}


class ConversationNotFoundError(ChatError):
    code = "conversation_not_found"
    status_code = 404


class TurnLimitError(ChatError):
    code = "turn_limit_reached"
    status_code = 409


class ConcurrentTurnError(ChatError):
    """Another request stored a turn of the same conversation first."""

    code = "concurrent_turn"
    status_code = 409


@dataclass(frozen=True)
class RetrievedChunk:
    chunk_id: str
    score: float


@dataclass(frozen=True)
class ChatTurnResult:
    conversation_id: str
    turn: int
    reply: str
    language: str
    citations: list[Citation]
    trace_id: str
    prompt_version: str
    context_status: ContextStatus
    retrieval: list[RetrievedChunk]
    tokens_in: int
    tokens_out: int
    cost_usd: float | None
    latency_ms: int
    flags: list[str] = field(default_factory=list)
    tools_called: list[str] = field(default_factory=list)


def _new_id(prefix: str) -> str:
    return f"{prefix}_{secrets.token_hex(8)}"


def _now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat()


class ChatService:
    def __init__(
        self,
        *,
        retriever: Retriever,
        llm: LLMProvider,
        prompts: PromptManager,
        store: ConversationStore,
        hotel_name: str,
        today: Callable[[], date],
        cost: CostFunction | None = None,
        max_turns: int = MAX_TURNS,
        max_tokens: int = MAX_TOKENS,
    ) -> None:
        self.retriever = retriever
        self.llm = llm
        self.prompts = prompts
        self.store = store
        self.hotel_name = hotel_name
        self.today = today
        self.cost = cost or (lambda model_id, usage: None)
        self.max_turns = max_turns
        self.max_tokens = max_tokens

    def handle(
        self,
        message: str,
        conversation_id: str | None = None,
        client_lang_hint: str | None = None,
    ) -> ChatTurnResult:
        started = time.perf_counter()
        conversation, previous_turns = self._load(conversation_id)
        if len(previous_turns) >= self.max_turns:
            raise TurnLimitError(
                f"conversation {conversation_id} reached the limit of {self.max_turns} turns",
                {"max_turns": self.max_turns},
            )
        previous_language = previous_turns[-1].language if previous_turns else None
        guess = detect_language(message, previous=previous_language, hint=client_lang_hint)
        if conversation is None:
            conversation = self._create(guess.language)
        turn_number = len(previous_turns) + 1
        trace_id = _new_id("t")

        flags: list[str] = []
        error: str | None = None
        query = retrieval_query([turn.user_message for turn in previous_turns], message)
        try:
            retrieval = self.retriever.retrieve(query)
        except EmbeddingError as embedding_error:
            # Same fallback as a model failure (Q-022): no context, no model call.
            retrieval = RetrievalResult(query=query, min_score=self.retriever.min_score)
            error = str(embedding_error)
            flags.append("retrieval_error")
            logger.error("chat.retrieval_error trace_id=%s error=%s", trace_id, embedding_error)
        user_turn = LLMMessage(
            role="user",
            content=[
                TextBlock(
                    text=build_user_turn(message, language=guess.language, chunks=retrieval.chunks)
                )
            ],
        )
        request = LLMRequest(
            system=conversation.system_prompt,
            messages=[*self.store.messages(conversation.id), user_turn],
            max_tokens=self.max_tokens,
            metadata={
                "trace_id": trace_id,
                "conversation_id": conversation.id,
                "prompt_version": conversation.prompt_version,
            },
        )

        response: LLMResponse | None = None
        if error is None:
            try:
                response = self.llm.generate(request)
            except LLMError as llm_error:
                error = str(llm_error)
                flags.append("llm_error")
                logger.error("chat.llm_error trace_id=%s error=%s", trace_id, llm_error)

        prompts = self.prompts.load(conversation.prompt_version)
        if response is None or response.stop_reason == "refusal":
            if response is not None:
                flags.append("llm_refusal")
            reply_text, citations, invalid = prompts.refusal(guess.language), [], []
            # The failed exchange stays out of the model history: it remains user/assistant.
            new_messages: list[LLMMessage] = []
        else:
            checked = check_citations(response.text, retrieval.chunks)
            reply_text, citations, invalid = checked.reply, checked.citations, checked.invalid
            if invalid:
                flags.append("guardrail.invalid_citation")
                logger.warning(
                    "guardrail.invalid_citation trace_id=%s ids=%s", trace_id, ",".join(invalid)
                )
            if response.stop_reason == "max_tokens":
                flags.append("max_tokens")
            # The assistant turn is stored exactly as returned (reasoning and all), not cleaned.
            new_messages = [user_turn, LLMMessage(role="assistant", content=response.content)]

        usage = response.usage if response else Usage()
        model_id = response.model_id if response else self.llm.model_id
        cost_usd = self.cost(model_id, usage) if response else None
        latency_ms = round((time.perf_counter() - started) * 1000)
        context_status: ContextStatus = "INSUFFICIENT" if retrieval.insufficient else "OK"
        result = ChatTurnResult(
            conversation_id=conversation.id,
            turn=turn_number,
            reply=reply_text,
            language=guess.language,
            citations=citations,
            trace_id=trace_id,
            prompt_version=conversation.prompt_version,
            context_status=context_status,
            retrieval=[
                RetrievedChunk(s.chunk.chunk_id, round(s.score, 4)) for s in retrieval.chunks
            ],
            tokens_in=usage.input_tokens,
            tokens_out=usage.output_tokens,
            cost_usd=cost_usd,
            latency_ms=latency_ms,
            flags=flags,
        )
        trace = self._trace(result, message, guess.method, guess.confidence, retrieval, query)
        trace.update(
            {
                "provider": self.llm.name,
                "model_id": model_id,
                "stop_reason": response.stop_reason if response else None,
                "llm_latency_ms": response.latency_ms if response else None,
                "invalid_citations": invalid,
                "error": error,
            }
        )
        try:
            self.store.save_turn(
                Turn(
                    conversation_id=conversation.id,
                    turn=turn_number,
                    trace_id=trace_id,
                    created_at=trace["created_at"],
                    language=guess.language,
                    user_message=message,
                    reply=reply_text,
                ),
                new_messages,
                trace,
                conversation.prompt_version,
            )
        except sqlite3.IntegrityError as conflict:
            raise ConcurrentTurnError(
                f"turn {turn_number} of conversation {conversation.id} was stored by another "
                "request; send the message again",
                {"turn": turn_number},
            ) from conflict
        logger.info(
            "chat.turn trace_id=%s conversation_id=%s turn=%d lang=%s context=%s "
            "prompt_version=%s tokens_in=%d tokens_out=%d cost_usd=%s latency_ms=%d flags=%s",
            trace_id,
            conversation.id,
            turn_number,
            guess.language,
            context_status,
            conversation.prompt_version,
            result.tokens_in,
            result.tokens_out,
            cost_usd,
            latency_ms,
            ",".join(flags) or "-",
        )
        return result

    # --- Helpers ---------------------------------------------------------------------------

    def _load(self, conversation_id: str | None) -> tuple[Conversation | None, list[Turn]]:
        if conversation_id is None:
            return None, []
        conversation = self.store.get_conversation(conversation_id)
        if conversation is None:
            raise ConversationNotFoundError(f"conversation {conversation_id} does not exist")
        return conversation, self.store.turns(conversation_id)

    def _create(self, language: str) -> Conversation:
        prompts = self.prompts.load()
        conversation = Conversation(
            id=_new_id("c"),
            created_at=_now(),
            prompt_version=prompts.version,
            system_prompt=prompts.render_system(
                hotel_name=self.hotel_name, today=self.today(), language=language
            ),
            language=language,
        )
        self.store.create_conversation(conversation)
        return conversation

    def _trace(
        self,
        result: ChatTurnResult,
        message: str,
        language_method: str,
        language_confidence: float,
        retrieval: RetrievalResult,
        query: str,
    ) -> dict[str, Any]:
        used = {scored.chunk.chunk_id for scored in retrieval.chunks}
        return {
            "trace_id": result.trace_id,
            "conversation_id": result.conversation_id,
            "turn": result.turn,
            "created_at": _now(),
            "prompt_version": result.prompt_version,
            # Stored as written: PII redaction for logs and traces arrives in milestone 6 (Q-022).
            "message": message,
            "language": {
                "value": result.language,
                "method": language_method,
                "confidence": round(language_confidence, 4),
            },
            "retrieval": {
                "query": query,
                "min_score": retrieval.min_score,
                "context_status": result.context_status,
                "chunks": [
                    {
                        "chunk_id": scored.chunk.chunk_id,
                        "score": round(scored.score, 4),
                        "used": scored.chunk.chunk_id in used,
                    }
                    for scored in retrieval.candidates
                ],
            },
            "tools": [],
            "flags": result.flags,
            "reply": result.reply,
            "citations": [citation.chunk_id for citation in result.citations],
            "tokens_in": result.tokens_in,
            "tokens_out": result.tokens_out,
            "cost_usd": result.cost_usd,
            "latency_ms": result.latency_ms,
        }
