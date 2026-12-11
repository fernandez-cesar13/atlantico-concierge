"""Request and response bodies of the agent API (docs/spec.md 7.2)."""

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

MAX_MESSAGE_CHARS = 1000


class _ApiModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ChatRequest(_ApiModel):
    conversation_id: str | None = Field(default=None, max_length=64)
    """Omit it on the first message: the server creates the conversation."""
    message: str = Field(max_length=MAX_MESSAGE_CHARS)
    client_lang_hint: str | None = Field(default=None, max_length=8)

    @field_validator("message")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("message must not be empty")
        return value


class CitationOut(_ApiModel):
    chunk_id: str
    title: str
    snippet: str


class HandoffOut(_ApiModel):
    created: bool = False
    ticket_id: str | None = None


class RetrievalOut(_ApiModel):
    chunk_id: str
    score: float


class ToolCallOut(_ApiModel):
    name: str
    input: dict[str, Any]
    is_error: bool
    error_code: str | None
    error: dict[str, Any] | None = None
    """For a failed call, the error the model saw: code, message and details."""
    latency_ms: int
    output: dict[str, Any] | None = None


class DebugOut(_ApiModel):
    trace_id: str
    prompt_version: str
    tools_called: list[str]
    tools: list[ToolCallOut] = Field(default_factory=list)
    """Each tool call with its arguments, as stored in the trace (demo panel, spec 5.6)."""
    retrieval: list[RetrievalOut]
    context_status: Literal["OK", "INSUFFICIENT"]
    flags: list[str]
    tokens_in: int
    tokens_out: int
    cost_usd: float | None
    latency_ms: int


class ChatResponse(_ApiModel):
    conversation_id: str
    turn: int
    reply: str
    language: str
    citations: list[CitationOut]
    handoff: HandoffOut
    needs_clarification: bool = False
    debug: DebugOut | None = None
    """Only present when DEBUG_TRACE=true."""


class HealthResponse(_ApiModel):
    status: Literal["ok"] = "ok"


class ConfigResponse(_ApiModel):
    version: str
    llm_provider: str
    model_id: str
    embedding_provider: str
    prompt_version: str
    rag_top_k: int
    rag_min_score: float
    debug_trace: bool


class TracesResponse(_ApiModel):
    conversation_id: str
    traces: list[dict[str, Any]]
    """One trace per turn, oldest first, already redacted (spec 5.8)."""


class ErrorBody(_ApiModel):
    code: str
    message: str
    details: dict[str, Any] = Field(default_factory=dict)


class ErrorResponse(_ApiModel):
    error: ErrorBody
