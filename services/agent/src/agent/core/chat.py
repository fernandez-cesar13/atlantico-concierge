"""One chat turn with RAG and tools (docs/spec.md 4.2, 5.2, 8.4, T3.4 and T4.3).

1. Load the conversation, or create it and render its system prompt once (Q-021).
2. Detect the language of the message (Q-009).
3. Retrieve with the contextual query; below ``min_score`` the context is ``INSUFFICIENT``.
4. Append the new user turn and run the tool loop (history only grows, Q-012).
5. Check the citations, fall back to the "I don't know" template on a refusal or an error,
   and to the emergency reply with a handoff when the loop runs out of steps.
6. Store the turn and its trace.
"""

import logging
import re
import secrets
import sqlite3
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from typing import Any, Literal

from structlog.contextvars import bind_contextvars, bound_contextvars

from agent.core.agent_loop import MAX_TOOL_STEPS, LoopResult, run_agent_loop
from agent.core.citations import Citation, check_citations
from agent.core.history import build_user_turn, retrieval_query
from agent.core.language import detect_language
from agent.core.prompts import PromptManager, PromptSet
from agent.guardrails.injection import detect_message_injection
from agent.guardrails.output import (
    drop_unverified_amounts,
    has_content,
    language_mismatch,
    redact_foreign_pii,
)
from agent.guardrails.pii import PiiKind, redact, redact_tree, scan
from agent.providers.base import (
    LLMMessage,
    LLMProvider,
    ReasoningBlock,
    TextBlock,
    ToolResultBlock,
    Usage,
)
from agent.providers.embeddings import EmbeddingError
from agent.rag.query_translation import QueryTranslation, translate_query
from agent.rag.retriever import RetrievalResult, Retriever
from agent.storage.db import Conversation, ConversationStore, Turn
from agent.tools.handoff import Handoffs
from agent.tools.registry import ToolContext, ToolRegistry
from agent.tools.schemas import CreateHandoffArgs

logger = logging.getLogger("agent.chat")

MAX_TURNS = 30
MODEL_HIDDEN_PII: frozenset[PiiKind] = frozenset({"card", "id"})
"""Kinds of personal data the model never receives; it needs email and phone for the tools."""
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
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    """Trace of each tool call: name, input, is_error, error_code, latency_ms."""
    handoff_ticket: str | None = None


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
        tools: ToolRegistry | None = None,
        handoffs: Handoffs | None = None,
        max_turns: int = MAX_TURNS,
        max_tokens: int = MAX_TOKENS,
        max_tool_steps: int = MAX_TOOL_STEPS,
        query_translation: bool = False,
        public_contacts: Iterable[str] = (),
    ) -> None:
        self.retriever = retriever
        self.llm = llm
        self.prompts = prompts
        self.store = store
        self.hotel_name = hotel_name
        self.today = today
        self.cost = cost or (lambda model_id, usage: None)
        self.tools = tools
        self.handoffs = handoffs
        self.max_turns = max_turns
        self.max_tokens = max_tokens
        self.max_tool_steps = max_tool_steps
        self.query_translation = query_translation
        """Translate non-Spanish retrieval queries into Spanish first (D-024)."""
        self.public_contacts = tuple(public_contacts)
        """The hotel's own emails and phones: replies may give them (output guardrail)."""

    def handle(
        self,
        message: str,
        conversation_id: str | None = None,
        client_lang_hint: str | None = None,
    ) -> ChatTurnResult:
        """One turn; every log line it writes carries its ``trace_id`` (spec 5.8)."""
        trace_id = _new_id("t")
        with bound_contextvars(
            trace_id=trace_id, conversation_id=conversation_id, turn=None, lang=None
        ):
            return self._handle(trace_id, message, conversation_id, client_lang_hint)

    def _handle(
        self,
        trace_id: str,
        message: str,
        conversation_id: str | None,
        client_lang_hint: str | None,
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
        bind_contextvars(conversation_id=conversation.id, turn=turn_number, lang=guess.language)

        flags: list[str] = []
        error: str | None = None
        # Input guardrails (spec 8.5): personal data and prompt injection in the message.
        pii = scan(message)
        model_message = scan(message, only=MODEL_HIDDEN_PII).redacted
        flags.extend(f"pii.{kind}" for kind in sorted(pii.kinds))
        injection = detect_message_injection(message)
        if injection:
            flags.append("injection_suspected")
            logger.warning("guardrail.injection_suspected", extra={"pattern": injection})
        query = retrieval_query([turn.user_message for turn in previous_turns], model_message)
        prompts = self.prompts.load(conversation.prompt_version)
        translation: QueryTranslation | None = None
        if self.query_translation:
            translation = translate_query(
                self.llm,
                query,
                guess.language,
                prompts,
                {
                    "trace_id": trace_id,
                    "conversation_id": conversation.id,
                    "prompt_version": conversation.prompt_version,
                },
            )
            if translation is not None and translation.error is not None:
                flags.append("query_translation_error")
        also = [translation.text] if translation is not None and translation.text else []
        try:
            retrieval = self.retriever.retrieve(query, also=also, message=model_message)
        except EmbeddingError as embedding_error:
            # Same fallback as a model failure (Q-022): no context, no model call.
            retrieval = RetrievalResult(query=query, min_score=self.retriever.min_score)
            error = str(embedding_error)
            flags.append("retrieval_error")
            logger.error("chat.retrieval_error", extra={"error": error})
        user_turn = LLMMessage(
            role="user",
            content=[
                TextBlock(
                    text=build_user_turn(
                        model_message,
                        language=guess.language,
                        chunks=retrieval.chunks,
                        injection_suspected=injection is not None,
                    )
                )
            ],
        )
        transcript = [
            *(
                entry
                for turn in previous_turns
                for entry in (
                    {"role": "user", "text": turn.user_message},
                    {"role": "assistant", "text": turn.reply},
                )
            ),
            {"role": "user", "text": model_message},
        ]
        conversation_id = conversation.id

        def tool_context(messages: list[LLMMessage]) -> ToolContext:
            return ToolContext(conversation_id, messages, guess.language, transcript, prompts)

        loop: LoopResult | None = None
        history = self.store.messages(conversation.id)
        if error is None:
            loop = run_agent_loop(
                llm=self.llm,
                system=conversation.system_prompt,
                history=history,
                user_turn=user_turn,
                tools=self.tools.specs(prompts.tools) if self.tools else [],
                session=self.tools.session() if self.tools else None,
                context=tool_context,
                max_tokens=self.max_tokens,
                metadata={
                    "trace_id": trace_id,
                    "conversation_id": conversation.id,
                    "prompt_version": conversation.prompt_version,
                },
                max_steps=self.max_tool_steps,
            )
            if loop.outcome == "llm_error":
                error = loop.error
                flags.append("llm_error")
                logger.error("chat.llm_error", extra={"error": error})

        tool_calls = loop.tool_calls if loop else []
        handoff_ticket = next(
            (
                str(call.output["ticket_id"])
                for call in tool_calls
                if call.name == "create_handoff" and call.output and "ticket_id" in call.output
            ),
            None,
        )
        invalid: list[str] = []
        citations: list[Citation] = []
        output: _GuardedOutput | None = None
        if loop is not None and loop.outcome == "answer" and loop.final is not None:
            output = self._guard_output(
                loop.final.text, [*history, *loop.messages], guess.language, prompts
            )
            flags.extend(output.flags)
            if output.flags:
                logger.warning(
                    "guardrail.output",
                    extra={
                        "flags": output.flags,
                        "foreign_pii": output.foreign_pii,
                        "unverified_amounts": output.unverified_amounts,
                        "reply_language": output.reply_language,
                    },
                )
            checked = check_citations(output.text, retrieval.chunks)
            reply_text, citations, invalid = checked.reply, checked.citations, checked.invalid
            if invalid:
                flags.append("guardrail.invalid_citation")
                logger.warning("guardrail.invalid_citation", extra={"chunk_ids": invalid})
            if loop.final.stop_reason == "max_tokens":
                flags.append("max_tokens")
            new_messages = loop.messages
            if output.text != loop.final.text:
                # The history keeps the guarded answer, never the leaked or invented text.
                new_messages = [*loop.messages[:-1], _with_text(loop.messages[-1], output.text)]
        else:
            if loop is not None and loop.outcome == "refusal":
                flags.append("llm_refusal")
            if loop is not None and loop.outcome == "step_limit":
                flags.append("tool_step_limit")
                logger.warning("chat.tool_step_limit")
                reply_text, step_ticket = self._step_limit_reply(
                    prompts, tool_context(loop.messages), [call.name for call in tool_calls]
                )
                handoff_ticket = handoff_ticket or step_ticket
            else:
                reply_text = prompts.refusal(guess.language)
            if loop is not None and loop.used_tools:
                # Tools already ran (and may have changed something): keep the exchange and
                # close it with the reply the guest got, so the history stays valid.
                closing = LLMMessage(role="assistant", content=[TextBlock(text=reply_text)])
                new_messages = [*loop.messages, closing]
            else:
                # The failed exchange stays out of the model history (Q-022).
                new_messages = []

        if "card" in pii.kinds:
            warning = prompts.template("payment_data_warning", guess.language)
            reply_text = f"{warning}\n\n{reply_text}"

        responses = loop.responses if loop else []
        # The translation call counts in the turn's tokens and cost, not in its answer steps.
        billed = [
            *([translation.response] if translation and translation.response else []),
            *responses,
        ]
        usage = Usage(
            input_tokens=sum(r.usage.input_tokens for r in billed),
            output_tokens=sum(r.usage.output_tokens for r in billed),
        )
        model_id = responses[-1].model_id if responses else self.llm.model_id
        costs = [self.cost(r.model_id, r.usage) for r in billed]
        known_costs = [c for c in costs if c is not None]
        cost_usd = round(sum(known_costs), 8) if known_costs else None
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
            tools_called=[call.name for call in tool_calls],
            tool_calls=redact_tree([call.trace() for call in tool_calls]),
            handoff_ticket=handoff_ticket,
        )
        trace = self._trace(result, pii.redacted, guess.method, guess.confidence, retrieval, query)
        trace["retrieval"]["translated_query"] = translation.text if translation else None
        # Q-039: a follow-up also searches with the message alone.
        trace["retrieval"]["message_query"] = model_message if previous_turns else None
        trace.update(
            {
                "query_translation": (
                    {
                        "text": translation.text,
                        "error": translation.error,
                        "tokens_in": translation.response.usage.input_tokens
                        if translation.response
                        else 0,
                        "tokens_out": translation.response.usage.output_tokens
                        if translation.response
                        else 0,
                        "latency_ms": translation.response.latency_ms
                        if translation.response
                        else None,
                    }
                    if translation
                    else None
                ),
                "provider": self.llm.name,
                "model_id": model_id,
                "outcome": loop.outcome if loop else "retrieval_error",
                "stop_reason": responses[-1].stop_reason if responses else None,
                "llm_latency_ms": sum(r.latency_ms for r in responses) if responses else None,
                "llm_calls": [
                    {
                        "step": step,
                        "stop_reason": r.stop_reason,
                        "latency_ms": r.latency_ms,
                        "tokens_in": r.usage.input_tokens,
                        "tokens_out": r.usage.output_tokens,
                    }
                    for step, r in enumerate(responses, start=1)
                ],
                "tools": result.tool_calls,
                "handoff": {"ticket_id": handoff_ticket} if handoff_ticket else None,
                "invalid_citations": invalid,
                "foreign_pii": output.foreign_pii if output else [],
                "unverified_amounts": output.unverified_amounts if output else [],
                "reply_language": output.reply_language if output else None,
                "error": error,
            }
        )
        trace = redact_tree(trace)  # nothing personal is stored in clear (spec 8.5)
        try:
            self.store.save_turn(
                Turn(
                    conversation_id=conversation.id,
                    turn=turn_number,
                    trace_id=trace_id,
                    created_at=trace["created_at"],
                    language=guess.language,
                    user_message=pii.redacted,
                    reply=redact(reply_text),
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
            "chat.turn",
            extra={
                "prompt_version": conversation.prompt_version,
                "context_status": context_status,
                "tokens_in": result.tokens_in,
                "tokens_out": result.tokens_out,
                "cost_usd": cost_usd,
                "latency_ms": latency_ms,
                "tools": result.tools_called,
                "flags": flags,
            },
        )
        return result

    # --- Helpers ---------------------------------------------------------------------------

    def _guard_output(
        self, text: str, messages: list[LLMMessage], language: str, prompts: PromptSet
    ) -> "_GuardedOutput":
        """Output layer of spec 8.5 (the citation check runs after it)."""
        guest, tools, context = _sources(messages)
        flags: list[str] = []
        foreign = redact_foreign_pii(text, [*guest, *tools, *self.public_contacts])
        if foreign.kinds:
            flags.append("guardrail.foreign_pii")
            text = foreign.redacted
        text, amounts = drop_unverified_amounts(text, context, tools)
        if amounts:
            flags.append("guardrail.unverified_amount")
            if not has_content(text):
                text = prompts.refusal(language)
        reply_language = language_mismatch(text, language)
        if reply_language:
            flags.append("guardrail.language_mismatch")
        return _GuardedOutput(
            text=text,
            flags=flags,
            foreign_pii=sorted(foreign.kinds),
            unverified_amounts=amounts,
            reply_language=reply_language or language,
        )

    def _step_limit_reply(
        self, prompts: PromptSet, context: ToolContext, tools_called: list[str]
    ) -> tuple[str, str | None]:
        """Emergency reply when the loop runs out of steps: pass the case to reception."""
        if self.handoffs is None:
            return prompts.refusal(context.language), None
        args = CreateHandoffArgs(
            category="other",
            urgency="medium",
            reason="The assistant could not complete the guest's request (tool step limit).",
            summary="The assistant stopped after too many tool calls in one turn "
            f"({', '.join(tools_called) or 'none'}). See the last messages.",
        )
        try:
            handoff = self.handoffs.create(args, context)
        except Exception:  # the guest must still get an answer
            logger.exception(
                "chat.step_limit_handoff_failed conversation_id=%s", context.conversation_id
            )
            return prompts.refusal(context.language), None
        follow_up = "handoff_notified" if handoff.notified else "handoff_saved"
        reply = " ".join(
            [
                prompts.template("step_limit", context.language),
                prompts.template(follow_up, context.language, ticket_id=handoff.ticket_id),
            ]
        )
        return reply, handoff.ticket_id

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
            "flags": result.flags,
            "reply": result.reply,
            "citations": [citation.chunk_id for citation in result.citations],
            "tokens_in": result.tokens_in,
            "tokens_out": result.tokens_out,
            "cost_usd": result.cost_usd,
            "latency_ms": result.latency_ms,
        }


@dataclass(frozen=True)
class _GuardedOutput:
    text: str
    flags: list[str]
    foreign_pii: list[str]
    unverified_amounts: list[str]
    reply_language: str


_GUEST_MESSAGE = re.compile(r"<guest_message>\n?(.*?)\n?</guest_message>", flags=re.DOTALL)


def _sources(messages: list[LLMMessage]) -> tuple[list[str], list[str], list[str]]:
    """What the guest wrote, what the tools returned, and the documents of the conversation,
    for the output guardrails. The assistant's own earlier answers are left out: they prove
    nothing."""
    guest: list[str] = []
    tools: list[str] = []
    context: list[str] = []
    for message in messages:
        if message.role != "user":
            continue
        for block in message.content:
            if isinstance(block, TextBlock):
                guest.extend(_GUEST_MESSAGE.findall(block.text))
                # What the guest wrote proves nothing about prices: documents only.
                context.append(_GUEST_MESSAGE.sub("", block.text))
            elif isinstance(block, ToolResultBlock):
                tools.append(block.content)
    return guest, tools, context


def _with_text(message: LLMMessage, text: str) -> LLMMessage:
    """``message`` with its text blocks replaced by ``text`` (reasoning blocks are kept)."""
    content: list[Any] = [block for block in message.content if isinstance(block, ReasoningBlock)]
    content.append(TextBlock(text=text))
    return LLMMessage(role=message.role, content=content)
